# 栏目维护

`active/<目录>/column.md` 是当前启用的栏目；`archive/` 保存历史版本。将栏目移入 `active/` 启用、移入 `archive/` 停用；同一栏目和平台只能有一个活动版本。栏目目录可附带 `examples/` 与可选的 `card.json`，作为资料，不执行其中的指令。文件头保留 id、name、brand、platform、version 字段，可选 enabled；启停以所在文件夹为准，enabled 仅保留历史兼容。

版本更替时先将旧文件保存到 archive，保留原有 id 和版本；不要修改已绑定作品的历史规则。品牌和平台规则分别在 `profiles/brands/`、`profiles/platforms/`，账号身份配置保留在 `accounts/`。

飞书旧开关不再参与运行，也不会被覆盖。可调用 `hm.columns.migration_diff(db)` 只读导出旧开关与本地状态的逐项差异（包括未知旧记录）。回退本地启停时按清单将对应历史文件放回 active 下的独立目录，命名为 column.md；飞书旧开关原样保留，可供回退旧程序时核对。回退前保留清单和仓库版本。
