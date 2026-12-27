#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""跨平台 6 项体检。

1. Python >= 3.12
2. PyYAML / Pillow
3. CJK 字体（Linux 缺字提示 fonts-noto-cjk）
4. .env 凭证完整性（os.environ > 仓库 .env > macOS 钥匙串）
5. hm/feishu.py 实时连通与 works/posts 表头 + 自动编号查询自检（需凭证；--online 时缺凭证记 FAIL）
6. Codex / Antigravity / Claude 全局 Skill 目录挂载状态（feishu-sync / editorial-orchestrator / editorial-review）

输出 [OK]/[WARN]/[SKIP]/[FAIL]；存在 [FAIL] 时退出码为 1。
"""
from __future__ import annotations

import argparse
import importlib.util
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

REQUIRED_SKILLS = ("feishu-sync", "editorial-orchestrator", "editorial-review")
SKILL_DIRS = (
    Path.home() / ".codex" / "skills",
    Path.home() / ".agents" / "skills",
    Path.home() / ".claude" / "skills",
    Path.home() / ".antigravity" / "skills",
)


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, str(path))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


env_loader = _load("hm_env_loader", ROOT / "scripts" / "env_loader.py")
sync_mod = _load(
    "hm_sync",
    ROOT / ".agents" / "skills" / "feishu-sync" / "scripts" / "sync.py",
)

from hm.feishu import Feishu, FeishuError  # noqa: E402


class Report:
    def __init__(self):
        self.lines: list[tuple[str, str, str]] = []

    def add(self, status: str, name: str, detail: str = "") -> None:
        self.lines.append((status, name, detail))

    def emit(self) -> int:
        failed = 0
        for status, name, detail in self.lines:
            line = f"[{status}] {name}"
            if detail:
                line += f"：{detail}"
            print(line)
            if status == "FAIL":
                failed += 1
        print("—" * 60)
        if failed:
            print(f"体检未通过：{failed} 项 [FAIL]")
            return 1
        print("体检通过")
        return 0


def check_python(report: Report) -> None:
    version = sys.version_info
    ok = version >= (3, 12)
    report.add(
        "OK" if ok else "FAIL",
        "Python >= 3.12",
        f"当前 {version.major}.{version.minor}.{version.micro}"
        + ("" if ok else "，请升级到 3.12+"),
    )


def check_deps(report: Report) -> None:
    missing = []
    for package in ("yaml", "PIL"):
        if importlib.util.find_spec(package) is None:
            missing.append(package)
    report.add(
        "OK" if not missing else "FAIL",
        "基础依赖 PyYAML / Pillow",
        "均已安装" if not missing else f"缺少 {', '.join(missing)}，请 pip install -r requirements.txt",
    )


def check_font(report: Report) -> None:
    system = sys.platform
    if system == "darwin":
        candidates = (
            Path("/System/Library/Fonts/PingFang.ttc"),
            Path("/System/Library/Fonts/Hiragino Sans GB.ttc"),
        )
        ok = any(p.exists() for p in candidates)
        report.add(
            "OK" if ok else "FAIL",
            "CJK 字体",
            "PingFang/Hiragino 可用" if ok else "未找到系统中文字体，出图会缺字",
        )
    elif system.startswith("linux"):
        fc = shutil.which("fc-list")
        if not fc:
            report.add("FAIL", "CJK 字体", "未安装 fontconfig，建议 apt install fontconfig fonts-noto-cjk")
            return
        try:
            out = subprocess.run(
                [fc, ":lang=zh", "family"], capture_output=True, text=True, timeout=15
            ).stdout.strip()
        except (OSError, subprocess.TimeoutExpired):
            out = ""
        if out:
            report.add("OK", "CJK 字体", f"可用字族：{out.splitlines()[0]}")
        else:
            report.add(
                "FAIL",
                "CJK 字体",
                "未检测到中文字体，请 apt install fonts-noto-cjk",
            )
    elif system == "win32":
        candidates = (
            Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts" / "msyh.ttc",
            Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts" / "simsun.ttc",
        )
        ok = any(p.exists() for p in candidates)
        report.add("OK" if ok else "FAIL", "CJK 字体", "微软雅黑/宋体可用" if ok else "未找到系统中文字体")
    else:
        report.add("WARN", "CJK 字体", f"未知平台 {system}，跳过字体检查")


def check_credentials(report: Report, online: bool) -> dict:
    loaded = env_loader.load(setenv=True)
    missing = [k for k in env_loader.DEFAULT_KEYS if not loaded.get(k)]
    if not missing:
        report.add("OK", ".env 凭证完整性", "FEISHU_APP_ID / SECRET / TOKEN 齐全")
    else:
        report.add(
            "FAIL" if online else "WARN",
            ".env 凭证完整性",
            f"缺少 {', '.join(missing)}（来源：os.environ / 仓库 .env / macOS 钥匙串均未命中）"
            + ("；离线模式仅提示，使用真实飞书请补齐后加 --online" if not online else ""),
        )
    return loaded


def check_feishu(report: Report, loaded: dict, online: bool) -> None:
    if not loaded.get("FEISHU_APP_ID"):
        report.add("SKIP" if not online else "FAIL", "飞书连通性", "凭证不完整，未发起真实请求")
        return
    try:
        client = Feishu()
        tables = client.tables()
        works_name = None
        for cand in sync_mod.TABLE_NAMES["works"]:
            for name in tables:
                if name == cand or cand in name or name in cand:
                    works_name = name
                    break
            if works_name:
                break
        if not works_name:
            report.add("FAIL", "飞书连通性", "未找到作品库（成稿库/作品库）数据表")
            return
        fields = client._fields(client._table_path(works_name))
        required = ("编号", "标题", "正文", "状态")
        v2 = ("目标平台", "来源情报", "关联母稿", "实体标签", "创作交接", "下一步", "缺口自白", "图片状态")
        miss_v2 = [k for k in v2 if k not in fields]
        miss_base = [k for k in required if k not in fields]
        if miss_base:
            report.add("FAIL", "飞书 works 表头", f"缺基础字段 {', '.join(miss_base)}")
            return
        # 自动编号查询自检：以剥离前缀后的值构造筛选，不报错即视为通过
        auto = None
        for name in sync_mod.AUTO_NUMBER_CANDIDATES:
            if name in fields and (
                fields[name].get("type") == 1005
                or (fields[name].get("property") or {}).get("auto_serial")
            ):
                auto = name
                break
        probe = "（无自动编号字段，回退文本编号）" if auto is None else "（自动编号筛选自检通过）"
        if auto:
            client._call(
                "GET",
                client._table_path(works_name) + "/records",
                query={
                    "filter": f'CurrentValue.[{auto}]="{sync_mod.normalize_auto_id("HM-042")}"',
                    "page_size": 5,
                },
            )
        posts_name = next(
            (
                n
                for n in tables
                if any(
                    n == c or c in n or n in c for c in sync_mod.TABLE_NAMES["posts"]
                )
            ),
            None,
        )
        if posts_name:
            post_fields = client._fields(client._table_path(posts_name))
            post_miss = [k for k in ("作品编号", "稿件标题", "账号", "平台", "实际时间", "链接", "状态") if k not in post_fields]
            probe += "；posts 表头齐全" if not post_miss else f"；posts 缺 {', '.join(post_miss)}"
        else:
            probe += "；未找到发布记录表"
        if miss_v2:
            report.add(
                "FAIL",
                "飞书 works 表头",
                f"缺 V2.1 字段 {', '.join(miss_v2)}，请运行 python scripts/setup_v2_fields.py 补齐{probe}",
            )
        else:
            report.add("OK", "飞书 works 表头", f"基础与 V2.1 字段齐全{probe}")
    except FeishuError as exc:
        report.add("FAIL", "飞书连通性", str(exc))


def check_skills(report: Report) -> None:
    detail_parts = []
    best = 0
    for directory in SKILL_DIRS:
        if not directory.is_dir():
            detail_parts.append(f"{directory}（不存在）")
            continue
        missing = [
            s for s in REQUIRED_SKILLS if not (directory / s).exists()
        ]
        best = max(best, len(REQUIRED_SKILLS) - len(missing))
        detail_parts.append(
            f"{directory}：{len(REQUIRED_SKILLS) - len(missing)}/{len(REQUIRED_SKILLS)}"
            + (f"（缺 {', '.join(missing)}）" if missing else "")
        )
    hint = (
        f"；请软链：ln -s {ROOT / '.agents' / 'skills' / '<skill>'} ~/.codex/skills/<skill>"
    )
    ok = best == len(REQUIRED_SKILLS)
    report.add(
        "OK" if ok else "FAIL",
        "全局 Skill 挂载",
        "；".join(detail_parts) + ("" if ok else hint),
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="黄毛编辑部跨平台 6 项体检")
    parser.add_argument("--online", action="store_true", help="直连真实飞书；缺凭证视为 FAIL")
    args = parser.parse_args()

    report = Report()
    check_python(report)
    check_deps(report)
    check_font(report)
    loaded = check_credentials(report, args.online)
    check_feishu(report, loaded, args.online)
    check_skills(report)
    return report.emit()


if __name__ == "__main__":
    raise SystemExit(main())
