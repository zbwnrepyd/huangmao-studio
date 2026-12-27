---
name: feishu-sync
description: 使用时机：任何创作 Skill 需要读写飞书工作台时——拉取未处理情报、读取作品进度与交接、新建或更新作品行、上传图卡、登记发布记录；本 Skill 是全部创作流程的唯一飞书出入口。
---

# 飞书同步

全部创作流程读写飞书的唯一出入口，内置六项防丢稿保护。数据底座是飞书多维表格（情报库 / 作品库 / 发布记录），本地不留状态，进度以 `创作交接` 与 `下一步` 留存云端。

遵循根目录[工作约定](../../../AGENTS.md)。默认只读真实表；写操作（create/update/publish）仅在本 Skill 的命令下发生。

## 先手工做稿

- 一篇平台稿一行。公众号用标题、摘要、封面、正文、插图。小红书用标题、封面、按页排列的插图和文案。两个平台共用来源情报、创作交接、阶段附件、下一步。封面和阶段附件默认由主编在飞书添加，--images 只替换插图。
- 只保存值得接续的节点。每次保留已定角度、对标、已选证据与提纲，追加新决定，更新下一步。中间截图和阶段稿放阶段附件。私人草稿不发布，缺口自白单独存。讨论或只读请求不写表。
- 先读 schema。没有短编号列时，用实际返回的 W- 编号或主编填写的唯一编号。手填时也填品牌、目标平台。不得编造 HM-042。飞书发布登记只记录已发生的发布，不会发布到平台。

## 何时用

任何需要读飞书情报、读作品当前态、新建作品、增量更新作品（含传图）、登记发布，或需要实时核对表头字段名时。其余 Skill 一律通过本 Skill 访问飞书，不直接调用 hm/feishu.py。

## 六项防丢稿保护（内置，不可绕过）

1. 双重冲突检测 + 写后复核：update 前比对 `expected_rev`；全部图片上传完毕后、正式写入前再读一次云端 rev；写入后回读复核落库值。
2. 严格表头校验：payload 出现表头未命中的字段名（如字段被改名）立即报错中止，绝不静默丢弃。
3. 多图整套替换：全部图卡拿到 file_token 后才一次性替换插图；任意一张失败即中止，不破坏旧附件。
4. 正文变更标旧图：检测到正文变化、未传新图且原记录已有附件时自动置 `图片状态=图片需更新`；传新图置 `已同步`。
5. 多选实体防分裂：写入 `实体标签` 前读取该列已有 options，忽略大小写与空格优先复用，新词随当前记录提交，不修改整列配置，写入失败时报告。
6. 本地静默留底：覆盖文本前将旧值写入 `~/.hm-trash/<id>_<时间戳>.json`，自动清理 30 天前备份（仅本机防手滑，不承诺跨设备恢复）。

## 命令

先跑 `schema` 确认真实表头，再决定 payload 键名。`--id` 传飞书显示编号即可（如 `HM-042`，代码自动剥离前缀）。全部命令从仓库根执行：

- `python .agents/skills/feishu-sync/scripts/sync.py schema [--table works|posts|intel]`
  实时读字段名、类型与单选/多选 options，用于确认 payload 键名。
- `python .agents/skills/feishu-sync/scripts/sync.py intel-list`
  返回**所有未处理标记情报**（`晚上聊=True` 或 `我的想法` 非空，且状态非已处理/已归档），不限当天。
- `python .agents/skills/feishu-sync/scripts/sync.py pull [--id HM-042]`
  传 `--id` 返回该作品纯净当前态 JSON + `rev_hash`（后续 update 必带）；不传返回最近 10 条活跃作品摘要。
- `python .agents/skills/feishu-sync/scripts/sync.py create --payload '<json>'`
  明确新建一行作品。payload 键为 works 字段名（如 标题、品牌、栏目、目标平台、来源情报、关联母稿、实体标签、正文、创作交接、下一步、出处、事实依据）。返回新记录的显示编号（如 `HM-042`）。
- `python .agents/skills/feishu-sync/scripts/sync.py update --id HM-042 --expected-rev <hash> --payload '<json>' [--images a.png b.png] [--force]`
  严格增量更新。`--expected-rev` 必须来自最近一次 pull；冲突时中止并输出云端新 rev，绝不静默覆盖。`--force` 绕过冲突检测，仅主编明确授权时使用。`--images` 传整套图卡文件路径。
- `python .agents/skills/feishu-sync/scripts/sync.py publish --id HM-042 --title '<最终标题>' --url '<链接>' --published-at '<iso8601或毫秒>' [--account xhs|wx|mirror]`
  幂等登记发布：映射到 posts 现有字段（稿件标题 / 链接 / 实际时间），自动带入作品编号、平台、账号，并把 works 状态置为 `已发布`。重复执行会更新已有记录而非重复建行。仅主编亲自执行。

## 输出契约

stdout 固定输出 JSON；失败输出 `{"ok": false, "error": ...}` 到 stderr 并以退出码 1 结束。冲突场景 JSON 含 `cloud_rev`，由编排层转述给主编决定合并或 force。

## 凭证

按 系统环境变量 > 仓库根 `.env` > macOS 钥匙串 顺序加载 `FEISHU_APP_ID / FEISHU_APP_SECRET / FEISHU_APP_TOKEN`。缺凭证时命令立即报错，不带演示数据兜底。

## 关键字段名（物理表头为准）

works：`编号`（自动编号，显示如 HM-042）、`状态`、`品牌`、`栏目`、`目标平台`、`来源情报`、`实体标签`、`创作交接`、`下一步`、`标题`、`正文`、`插图`、`图片状态`、`缺口自白`、`出处、事实依据`、`关联母稿`、`弃稿原因`。posts：`作品编号`、`稿件标题`、`账号`、`平台`、`实际时间`、`链接`、`状态`。表头以 `schema` 实时返回为准。

