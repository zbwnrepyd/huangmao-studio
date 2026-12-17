# 黄毛 Benchmark × AI Startups 编辑部

用飞书管理选题、稿件、排期和运营数据，用 GitHub Actions 定时采集，用 Codex 做研究和写作。最后的事实核验和平台发布由主编完成。小红书一套图文为 1 张封面和 5 张问答卡，公众号长文另存。镜像号可以共用小红书作品。

## 从这里开工

**日常只用三个入口。** 白天用「01 情报中心 → 白天读报」，晚间用「02 创作中心 → 今日待处理」，发布后用「03 运营中心 → 24小时回填 / 7天回填」。需要查原始跑分和公司事件时再进「04 研究档案」。[四区使用和原表去向](docs/工作室.md)

在 Mac 上打开最新项目目录，确保已登录 Codex CLI、安装 Python 3.12 或更新版，运行 `bash scripts/start.sh`。首次会安装项目依赖。若当前终端尚未配置飞书，按提示输入应用 ID、应用密钥、多维表格标识，仅供本次进程使用。不要在聊天里发凭证。脚本验证连接后自动进入 Codex。若使用 Antigravity，在项目终端运行 `bash scripts/start.sh --brief`，请助手读 `AGENTS.md` 和 `runtime/今晚开工.json`。

| 你说 | 编辑部做什么 |
|---|---|
| 开工 | 先读标记和想法，再补候选，首屏共至多五项，附在写稿件概览 |
| 选第二个，做小红书快速稿，先讨论 | 查原始评测和反例，一次给出观点、选材和叙事顺序，等你确定 |
| 观点保留，第二张图换成原始榜单，按这个方案试排 | 记录已确认的方案，本地生成六张预览图、正文、核稿单和云稿底稿。不会上传正文 |
| 改做公众号深度稿，先谈证据 | 分步讨论观点、选材与大纲。已有母稿可衍生独立选题，重新核实 |
| 把这份稿件登记到创作中心 | 经明确指示才登记新版本。你手动更新飞书文档，在「继续创作」填云稿链接 |
| 以云端最新版重新预览 | 只读云稿，在本地试排。最终核实、排期与发布由你操作 |

[快速与深度制作](docs/编辑.md) · [飞书视图](docs/视图.md) · [云端定稿](docs/云端定稿.md) · [增删栏目](columns/README.md)

**换栏目**　在「90 设置 · 栏目 → 栏目管理」勾选或停用。默认小红书七个、公众号四个，另有「AI公司介绍」示例待启用。规范随仓库分发，飞书控制启用版本。在 GitHub 添加栏目后，本机也要更新项目文件。

## 首次搭建新工作室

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
| check-write | 新建或复用「90 系统 · 预算」，写入并回读编号为 connection 的一行 |
| init | 初始化 8 张在用表，登记信源和栏目。账号来自 accounts/config.json。保留原表和人工开关 |
| form | 在「01 情报中心」建立私用「随手记」表单，关闭分享 |
| views | 建立日常视图，保留自行改过的同名视图 |
| cycle | 处理人工投稿、更新到期信源、整理手机阅读和最多五条规则选题。复盘另行运行 |

## 每天实际怎么用

**手机阅读**　首页每个事件只留一条。如有「同题来源」，点开记录可比对不同原文。需要深挖时，切到六个[分类视图](docs/视图.md)或「全部情报」。渠道和人工分工见[信源清单](docs/信源.md)。打开「01 情报中心 → 白天读报」里的一条「手机速读」，看中文标题、摘要、原文证据和出处。判断留给你。可以只勾「晚上聊」，也可以直接填「我的想法」，两种操作任选其一。无中文摘录时保留原文。详见 [Flash 额度与手机工作流](docs/Flash.md)。

**手机投稿**　从「01 情报中心 → 随手记」提交链接、备注或附件，至少填一项。原图留在投稿行，下一轮采集处理。重复链接保留附件并把备注并入已有情报。系统不下载用户链接，不自动识别截图文字。

**选题**　打开「02 创作中心 → 今日待处理」。每天规则筛选最多 5 条，不凑数。不用填分数。先看黄毛切入角度、亮点和视觉抓手，再决定做、换角度或弃用。需要多信源合成选题时，用下方 Codex 路线。资料不足时可自行补充情报和评测名。

**写作与排期**　请用下方本地 Codex 命令完成选题、写作、预览、审核、导出和发布登记。GitHub 的「应急预览与导出」只读已有作品。飞书文档导出保留为本地可选命令。系统不会替你发布。

**情报筛选**　先按中英文标题、摘要和备注识别评测与方法，再按证据角色、反馈和时间排序，每个事件保留一条代表进入前 40。明确转载保留原始行，复测、质疑和后续分别编号，14 天内有明确对象才关联。飞书情报库按「事件编号」分组，结合「证据角色」和「关联事件」查看。信源角色与独立性是核查提示，不能证明第三方独立。无摘要的人工链接保留待补，不提交外部模型。

**升级旧库**　已完成四区迁移的工作室只需更新本地代码。旧版请先处理旧收件箱，再运行 upgrade。保留原表和数据，改用「随手记」投稿。RSS 优先正文，最多 4000 字符。允许回补的源每轮最多尝试回补 3 条同源 HTTPS 空摘要。连续 3 轮没有新增，轮询间隔翻倍，自动延长最多到 48 小时。失败重试间隔 2 至 24 小时。cycle 和 collect 默认单轮最多处理 500 条新增情报、跑分及人工收件，超出时回滚超额信源并保留成功时间。飞书累计写入上限 1000 行，超过时停止当前批次。可用 HM_MAX_INTAKE 和 HM_MAX_WRITES 调整。

**核稿与回测**　稿件 facts 用结论、情报编号、原文摘录绑定证据。核稿单提示未经摘录支持的数字与模型名称，旧稿仍可用。可在情报库「筛选反馈」手填「值得写」或「不相关」，未标注不算负例。执行以下命令按采集日回放当前规则。样本可能含私人备注，只留在本地。数据反映人工判断，不衡量发布表现。

```bash
mkdir -p runtime
python -m hm samples > runtime/samples.json
python -m hm.calibrate runtime/samples.json
```

改动已审正文、五问或来源后需重新审核和排期。操作员可以直接编辑飞书数据，审核检查只在程序入口生效。请勿原地覆盖已发布的历史稿件。每次正式修订请从原选题生成新作品。

**复盘**　打开「03 运营中心」，按账号找到对应发布行，在「24小时回填」和「7天回填」分别填写累计值。也可用[统一 CSV](examples/数据回填.csv)导入。周报和 30 天报告在「复盘报告」查看。填写「下周调整」后，下次选题将参考最新反馈。[统计口径](docs/复盘.md)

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
# 请 Codex 使用 huangmao-research 阅读今日情报，写出 runtime/提案.json
python -m hm propose --file runtime/提案.json
python -m hm select 选题编号
python -m hm columns
python -m hm plan 选题编号 --mode 快速 --platform 小红书 --column 黄毛实测 > runtime/写作资料.json
# 确认观点、选材和脉络后，由 Codex 整理决策文件
python -m hm decide 选题编号 --file runtime/决策.json
# 本地写作后先试排
python -m hm proof 选题编号 --platform 小红书 --file runtime/稿件.json
# 决定登记这份稿件后再导入
python -m hm draft 选题编号 --platform 小红书 --file runtime/稿件.json
# 手动更新飞书文档，填入创作中心的云稿链接并授权应用读取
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
