#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""统一凭证加载器（零外部依赖，不依赖 python-dotenv）。

优先级：os.environ > 仓库根目录 .env（自解析 KEY=VALUE 与 export 前缀）> macOS 钥匙串。
非 macOS 自动跳过钥匙串。
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

# 与 scripts/desktop_credentials.py 保持一致的钥匙串约定
KEYCHAIN_SERVICE = "cn.huangmao.studio.feishu"
KEYCHAIN_ACCOUNT = "desktop"

# 默认关注的凭证键（hm/feishu.py 与采集/复盘共用，注意是 FEISHU_APP_TOKEN）
DEFAULT_KEYS: tuple[str, ...] = ("FEISHU_APP_ID", "FEISHU_APP_SECRET", "FEISHU_APP_TOKEN")


def repo_root(start: Path | None = None) -> Path:
    """向上定位仓库根：含 hm/feishu.py 的目录，兜底 agent.yaml 或 .git。"""
    cur = Path(start) if start else Path(__file__).resolve()
    for p in [cur, *cur.parents]:
        if (p / "hm" / "feishu.py").is_file():
            return p
    for p in [cur, *cur.parents]:
        if (p / "agent.yaml").is_file() or (p / ".git").exists():
            return p
    return cur


def parse_dotenv(text: str) -> dict[str, str]:
    """解析 .env 文本：KEY=VALUE、export KEY=VALUE、# 注释、引号包裹值。"""
    out: dict[str, str] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export ") :].strip()
        if "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        # 简单行内注释：值外 " #" 起截断
        if " #" in value:
            value = value.split(" #", 1)[0].rstrip()
        if key and all(c.isalnum() or c == "_" for c in key):
            out[key] = value
    return out


def load_dotenv(path: Path | None = None) -> dict[str, str]:
    """读取仓库根 .env（不存在返回空 dict，不报错）。"""
    p = Path(path) if path else repo_root() / ".env"
    if p.is_file():
        try:
            return parse_dotenv(p.read_text(encoding="utf-8"))
        except OSError:
            return {}
    return {}


def keychain_credentials() -> dict[str, str]:
    """macOS 钥匙串读取（JSON blob，约定见 desktop_credentials.py）；非 macOS 返回空。"""
    if sys.platform != "darwin":
        return {}
    try:
        result = subprocess.run(
            [
                "security",
                "find-generic-password",
                "-s",
                KEYCHAIN_SERVICE,
                "-a",
                KEYCHAIN_ACCOUNT,
                "-w",
            ],
            capture_output=True,
            text=True,
            timeout=10,
        )
    except (OSError, subprocess.TimeoutExpired):
        return {}
    if result.returncode != 0:
        return {}
    secret = result.stdout.strip()
    if not secret:
        return {}
    try:
        data = json.loads(secret)
    except json.JSONDecodeError:
        return {}
    if not isinstance(data, dict):
        return {}
    return {
        str(k): str(v)
        for k, v in data.items()
        if isinstance(k, str) and isinstance(v, str) and k
    }


def load(keys: tuple[str, ...] = DEFAULT_KEYS, setenv: bool = True) -> dict[str, str]:
    """合并三层来源并（默认）以 setdefault 回填 os.environ，供 Feishu() 直接使用。

    返回仅含 keys 中命中项的 dict。
    """
    merged = load_dotenv()
    if any(not os.environ.get(k) and not merged.get(k) for k in keys):
        merged = {**keychain_credentials(), **merged}
    merged.update({k: os.environ[k] for k in keys if os.environ.get(k)})
    if setenv:
        for k, v in merged.items():
            if k in (*keys, "FEISHU_TABLE_WORKS", "HM_TABLE_IDS") and v and not os.environ.get(k):
                os.environ[k] = v
    return {k: merged[k] for k in keys if merged.get(k)}


if __name__ == "__main__":
    found = load(setenv=True)
    for k, v in found.items():
        print(f"{k} 已配置")
    if not found:
        print("未找到任何凭证：os.environ、仓库 .env 与 macOS 钥匙串均无命中。")
        sys.exit(1)

