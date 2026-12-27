# 黄毛编辑部 V2.1 Phase 1 & 2 快速落地说明

## 1. 解压覆盖到仓库根目录

将压缩包解压至 `huangmao-studio` 仓库根目录，不会删除任何现有旧文件（旧系统清理按规范排在稳定运行 2 周后的 Phase 6）：

- `scripts/env_loader.py`：统一环境变量加载器（系统环境 > `.env` > macOS 钥匙串）
- `scripts/doctor.py`：跨平台 6 项一键体检脚本
- `.agents/skills/feishu-sync/`：唯一飞书同步 Skill（复用现有 `hm/feishu.py`）
- `.agents/skills/editorial-orchestrator/`：高自由度轻量创作协作 Skill
- `.agents/skills/editorial-review/`：零侵入外围核稿 Skill
- `tests/test_feishu_sync_v2.py`：离线单元测试（9 组核心红线场景）

## 2. 验证与体检（60 秒）

```bash
# 1. 跑通离线单测（无需飞书凭证）
python3 -m unittest tests/test_feishu_sync_v2.py -v

# 2. 复制 .env.example 为 .env 并填入 FEISHU_APP_ID / FEISHU_APP_SECRET / FEISHU_APP_TOKEN 后体检
python3 scripts/doctor.py
```

## 3. 全局挂载 Skill（跨目录随手调用）

如需在任意目录下用 Codex / Antigravity 直接调用，将 `.agents/skills/` 下的三个目录软链接到客户端全局 Skill 目录（例如 `~/.codex/skills/`）：

```bash
mkdir -p ~/.codex/skills
ln -sf "$(pwd)/.agents/skills/feishu-sync" ~/.codex/skills/feishu-sync
ln -sf "$(pwd)/.agents/skills/editorial-orchestrator" ~/.codex/skills/editorial-orchestrator
ln -sf "$(pwd)/.agents/skills/editorial-review" ~/.codex/skills/editorial-review
```
