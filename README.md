# 黄毛 Benchmark × AI Startups 编辑部

用飞书管理选题、稿件、排期和运营数据，用 GitHub Actions 定时采集，用 Codex 做研究和写作。最后的事实核验和平台发布由主编完成。小红书一套图文为 1 张封面和 5 张问答卡，公众号长文另存。镜像号可以共用小红书作品。

## 先在 GitHub 接通飞书

1. 解压整个项目。Mac 上已安装并登录 GitHub CLI 时，可在项目目录运行 `bash scripts/publish.sh`。它会提示确认后创建一个新私有仓库。也可用 [GitHub Desktop](https://desktop.github.com/) 将解压目录作为新仓库提交并发布为私有仓库。用 Finder 上传时按 Command + Shift + . 显示隐藏文件。**仓库首页要直接看见 hm、.github 和 .agents**。只上传 ZIP 或多套一层目录不会触发工作流。
2. 进新仓库 **Settings → Secrets and variables → Actions → Secrets → New repository secret**，分别添加下表三项。不要把值放进代码、聊天或 Actions 运行参数。应用需在目标表有管理权限，详见[飞书接入](docs/飞书接入.md)。
3. 到 **Actions → 黄毛编辑部 → Run workflow**，选择默认分支。按下方顺序分别运行，每项成功再继续。若 GitHub 提示工作流未启用，先在仓库中启用 Actions。
4. 首次采集核对无误后，到同一设置页的 **Variables** 新增仓库变量 `HM_ENABLED`，值填小写 `true`。每两小时的第 23 分钟检查一次，按信源间隔运行。删除该变量或改为 false 可暂停定时任务。GitHub 调度可能延迟，手动运行独立可用。

| Secret 名称 | 从哪里取 |
|---|---|
| FEISHU_APP_ID | 黄毛编辑部 → 凭证与基础信息 → App ID |
| FEISHU_APP_SECRET | 同一页面的 App Secret |
| FEISHU_APP_TOKEN | 独立多维表格网址里 /base/ 后、问号前的标识。勿填临时访问令牌或 tbl 开头的数据表编号 |

| 操作 | 成功后看什么 |
|---|---|
| check | 在 GitHub 侧用应用凭证列出表。首次应看到原有表数量 |
| check-write | 新建或复用「工作台」，写入并回读编号为 connection 的一行 |
| init | 补齐 18 张业务表、5 条自动信源、人工入口、3 个账号和编辑规范。保留原表，重复执行不重置开关 |
| form | 建立私用「人工收件箱填报」视图。若飞书拒绝创建表单，可按接入说明手建，或直接在收件箱填行 |
| cycle | 处理人工提交、更新到期信源、生成规则选题、复盘与今日工作台。失败的信源单独标记，其他来源保留 |

## 每天实际怎么用

**手机**　把「人工收件箱填报」加到常用。链接、备注或附件至少填一项。写上评测名更利于选题。截图原件保留在收件箱，情报用收件编号追溯。系统不下载任意用户链接，也不自动识别截图文字。

**选题**　打开「工作台」，从「选题库」选择待处理项。每天规则筛选最多 5 条，不凑数。编辑评分按有趣、知识、共鸣各 1–3 分计算，小红书至少 6 分，公众号至少 7 分。需要多信源合成选题时，用下方 Codex 路线。资料不足时可自行补充情报和评测名。

**写作与排期**　推荐在本地 Codex 做研究，也可在私有仓库的 **Actions → 单篇编辑与排期** 逐次执行下表。未配置模型时 draft 只生成带【待补】的模板，可在飞书作品库编辑，或通过 Codex 导入完整稿。动作只登记排期，平台后台需手动设置定时发布。

| 操作 | 输入 | 输出 |
|---|---|---|
| select | 选题编号 | 状态变为已选。也可以直接在飞书选题库改为已选 |
| draft | 选题编号和账号，按需勾选 ai | 作品库新增草稿。xhs 为小红书，wx 为公众号，mirror 为镜像 |
| preview | 作品编号 | 下载本次运行底部的 editorial-output 预览包。检查文字和图片顺序 |
| doc | 作品编号 | 可选，将正文及出处导出为飞书文档。涉及共享目录和额外权限，见接入说明。后续以作品库为准 |
| approve | 作品编号，人工核实后勾选 verified | 记录当前版本。商单须先在作品库勾选商单合作，正文标明合作或广告 |
| export | 作品编号 | 在运行结果的 Artifacts 下载核稿单和成稿。小红书另含 6 张 PNG。下载保留 3 天 |
| schedule | 作品编号，账号，北京时间如 2027-01-08 20:00 | 生成发布编号。同一套小红书卡片可再选 mirror 单独排期 |
| published | 发布编号，实际公开链接，时间可选 | 人工发布成功后登记。留空取当前时间 |

改动已审正文、五问或来源后需重新审核和排期。操作员可以直接编辑飞书数据，审核检查只在程序入口生效。请勿原地覆盖已发布的历史稿件。每次正式修订请从原选题生成新作品。

**复盘**　发布满 24 小时和 7 天，按「发布编号」填写「运营快照」。支持批量粘贴到飞书或用[统一 CSV 格式](examples/数据回填.csv)导入。不同平台的原始导出表头需先映射。执行 cycle 或 review 刷新，在「复盘」填写下周调整，下一次 brief 会带上。详见[统计口径](docs/复盘.md)。

## 本地 Codex 路线

在 Codex 桌面端打开解压后的目录。使用 Python 3.12 及以上，macOS 使用系统苹方，Linux 安装 fonts-noto-cjk。以下命令在项目根目录执行。

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m hm demo
```

演示完全离线，所有虚构数据都在 runtime/demo。可用 `python -m hm init` 和 `python -m hm cycle` 在本地独立库试采公开信源，不会同步到飞书。

GitHub Secrets 只供工作流使用。Mac 上要由本机读写同一张飞书表，在你自己的终端执行 `source scripts/local.sh`，按提示输入三项，脚本不回显、不写文件。启动本机 Codex CLI 时从同一个已配置的终端启动，以便继承环境变量。桌面端如未继承，可让 Codex 只处理你导出的 JSON，在终端亲自导入。请勿在聊天中粘贴密钥。

```bash
mkdir -p runtime
python -m hm brief > runtime/今日情报.json
# 请 Codex 使用 huangmao-editor 阅读今日情报，写出 runtime/提案.json
python -m hm propose --file runtime/提案.json
python -m hm select 选题编号
python -m hm brief --topic 选题编号 --platform 小红书 > runtime/写作资料.json
# 请 Codex 核实原始来源，写出 runtime/稿件.json
python -m hm draft 选题编号 --platform 小红书 --file runtime/稿件.json
python -m hm preview 作品编号
# 仅在本人核对完毕后运行
python -m hm approve 作品编号 --verified
python -m hm export 作品编号
python -m hm schedule 作品编号 xhs '2027-01-08 20:00'
python -m hm published 发布编号 'https://example.org/替换成真实链接'
python -m hm review --csv runtime/回填.csv
```

也可用 `python -m hm list 选题库` 查看编号。不要让两个客户端同时写同一批记录。运行完可关闭终端或执行 `unset HM_MODE FEISHU_APP_ID FEISHU_APP_SECRET FEISHU_APP_TOKEN`。

[编辑说明](docs/编辑.md) · [信源配置](docs/信源.md) · [工作室结构](docs/工作室.md) · [飞书接入](docs/飞书接入.md) · [GitHub 密钥说明](https://docs.github.com/zh/actions/how-tos/write-workflows/choose-what-workflows-do/use-secrets)
