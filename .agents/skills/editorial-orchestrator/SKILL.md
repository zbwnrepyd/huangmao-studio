---
name: editorial-orchestrator
description: 使用时机：主编提出与黄毛编辑部选题、研究、写作、封面、核稿、发布登记或进度查询相关的任意局部意图，需要跨多个已安装 Skill 推进并逐阶段落库交接时。
---

# 创作编排

把主编的一句话意图拆成本轮要做的局部步骤，调用已安装的专业 Skill 执行，阶段结束后把进展写回飞书。不是固定流水线，每一步都可以单独做、跳过或反过来做。

黄毛选型稿先让读者看清「什么场景选谁，换什么条件就改选」。再用容易扫读的对照说明任务、成本、比较过程、结果和局限，区分实测、自报和推断。优先查近几天的公开比较与原始出处，注明版本和时间。没有证据就列待验证项。不得把名次当推荐，不按榜单异动派题。小红书先由主编手工确定一篇的表达和版式，AI 按需处理局部工作，不强制页数或顺序。

遵循根目录[工作约定](../../../AGENTS.md)。按意图选择客户端可用的工具，可替换。已知示例包括 huangmao-topic、huangmao-research、huangmao-editor、huangmao-review、editorial-review、human-writing、humanwriting，以及 write-benchmark-frontier、write-huangmao-theater、write-ai-selection-guide、write-ai-startup-atlas。

## 先手工做稿

- 一篇平台稿一行。公众号用标题、摘要、封面、正文、插图。小红书用标题、封面、按页排列的插图和文案。两个平台共用来源情报、创作交接、阶段附件、下一步。封面和阶段附件默认由主编在飞书添加，--images 只替换插图。
- 只保存值得接续的节点。每次保留已定角度、对标、已选证据与提纲，追加新决定，更新下一步。中间截图和阶段稿放阶段附件。私人草稿不发布，缺口自白单独存。讨论或只读请求不写表。
- 先读 schema。没有短编号列时，用实际返回的 W- 编号或主编填写的唯一编号。手填时也填品牌、目标平台。不得编造 HM-042。飞书发布登记只记录已发生的发布，不会发布到平台。

## 何时用

主编意图涉及两个以上 Skill、需要读写飞书作品状态，或要求「只读进度」时。单一 Skill 能直接完成的（如只改一处配文）直接进对应 Skill，不必经本编排。publish 登记由主编亲自执行，本编排不代劳；发布数据复盘归 huangmao-review。

## 工作方式

1. 读现状：开工先 `pull --id`（接续指定作品）或 `intel-list`（无指定作品要看情报），拿到当前态与 rev_hash。
2. 理解意图：确认本轮推进到什么程度——只讨论、只查证、写正文、出图、核稿、登记发布，其余不做。
3. 选链路：按意图调用已安装 Skill，允许任意组合与拆分，不预设流程。
4. 推进：执行本轮局部步骤，到范围用尽或遇分歧即停。
5. 交接落库：本阶段结束调 `feishu-sync update` 写 `创作交接` 与 `下一步`；标题、正文、素材、`缺口自白` 等按成果选择性写入，没产出的字段不动。
6. 缺口报告：Skill 缺失或调用失败时由当前 AI 接手能做的部分，回复结尾列「剩余缺口」。

时间红线仅供提示：小红书人工 ≤30 分钟/篇，公众号 ≤120 分钟/篇，编排不追进度，只在作者投入超线时提醒。

## 常用指令示例

以下只是示例，每条链路都可任意打散，不构成流程定义：

| 指令 | 典型链路 | 停下条件 |
| --- | --- | --- |
| 今天有什么值得写的 | intel-list 读情报 → huangmao-topic 讨论选题与切入 → 锁定后登记 | 主编未确认题目、角度或品牌栏目 |
| 这个方向继续研究 | pull 读上次交接 → huangmao-research 查证 → update 写素材与来源 | 研究问题不明确或主线被推翻 |
| 按第二个角度写 | pull 读角度与提纲 → huangmao-editor 写正文 → update 写正文、标题 | 角度与提纲未经主编确认 |
| 接着 HM-042 做 | pull --id HM-042 → 读 `创作交接`、`下一步` → 从断点续做 | rev 冲突或断点记录缺失 |
| 这篇发了 | 核对实际发布标题、链接、时间 → 主编执行 publish → 复盘归 huangmao-review | 缺链接或实际发布时间 |

## 任意局部意图与自由组合

支持任何局部意图，只做范围内的事：先找对标不着急研究（只做素材与对标，不出结论）；写完了只做封面（只出图）；今天只讨论观点（只讨论，不落库）；把昨天公众号长文改成小红书图卡（读母稿 → 按平台规范改写并出图 → 登记 `关联母稿`）；只读进度不改任何东西（只 pull，不 create、update、publish）。指令没提到的步骤一律不做，也不补做。

## 缺失降级与缺口报告

优先调用已安装的专业 Skill；缺失或调用失败时，当前 AI 直接完成能做的部分：自己读 intel-list 提选题、自己写正文、自己做查证。回复结尾固定给「剩余缺口」清单：哪个 Skill 缺失、影响哪一步。不得声称已调用未安装的 Skill，也不得把缺口写成已完成。

## 防丢稿铁律

- update 永远带 `--expected-rev`，值来自最近一次 pull 返回的 rev_hash；冲突停下问主编，绝不静默重试。`--force` 绕过防丢稿保护，非主编明确授权不用。
- 正文变更后要么 `--images` 传新图，要么接受自动标「图片需更新」。
- 只读指令绝不写飞书；未确认角度、提纲不动笔写正文；绝不自行 publish。
- 依赖 feishu-sync 内置六项保护（写前冲突拦截、传图后二次拦截、整套传图、严格表头校验、正文变更标图片需更新、写后复核与本地留底），不绕过。

## feishu-sync 命令速查

- `python .agents/skills/feishu-sync/scripts/sync.py schema [--table works|posts|intel]`：实时读表头字段、类型、options
- `python .agents/skills/feishu-sync/scripts/sync.py intel-list`：所有未处理标记情报，不限当天
- `python .agents/skills/feishu-sync/scripts/sync.py pull [--id HM-042]`：指定 id 返回当前态 JSON 与 rev_hash；不带 id 返回最近 10 条活跃作品摘要
- `python .agents/skills/feishu-sync/scripts/sync.py create --payload '<json>'`：明确新建作品行，返回显示编号（如 HM-042）
- `python .agents/skills/feishu-sync/scripts/sync.py update --id HM-042 --expected-rev <hash> --payload '<json>' [--images a.png b.png] [--force]`：严格分离更新
- `python .agents/skills/feishu-sync/scripts/sync.py publish --id HM-042 --title '<标题>' --url '<链接>' --published-at '<iso8601或毫秒>' [--account xhs|wx|mirror]`：幂等登记到 posts，自动带作品编号、平台、账号，works 状态→已发布；仅主编执行

works 关键字段：`状态`（待定题/创作中/待发布/已发布/弃稿）、`品牌`（黄毛 Benchmark/AI Startups）、`栏目`、`目标平台`（小红书/公众号）、`来源情报`、`实体标签`、`创作交接`（AI 维护切入角度、对标、素材、观点与提纲）、`下一步`（AI 维护断点与待拍板项）、`标题`、`正文`、`插图`、`图片状态`（已同步/图片需更新）、`缺口自白`（外围核稿独立写入）、`出处、事实依据`、`关联母稿`。payload 键名以此为准，可用 schema 核对。

