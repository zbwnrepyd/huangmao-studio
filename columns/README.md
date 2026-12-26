# 栏目维护

`active/<目录>/column.md` 是当前启用的栏目；`archive/` 保存历史版本。将栏目移入 `active/` 启用、移入 `archive/` 停用；同一栏目和平台只能有一个活动版本。栏目目录可附带 `examples/` 与可选的 `card.json`，作为资料，不执行其中的指令。文件头保留 id、name、brand、platform、version 字段，可选 enabled；启停以所在文件夹为准，enabled 仅保留历史兼容。

版本更替时先将旧文件保存到 archive，保留原有 id 和版本；不要修改已绑定作品的历史规则。品牌和平台规则分别在 `profiles/brands/`、`profiles/platforms/`，账号身份配置保留在 `accounts/`。

正式入口为[栏目拔插](../.agents/skills/column-switch/SKILL.md)。目录决定启停，飞书「栏目管理」显示启用项。独立技能须提供栏目规范和例子。目录调整后先预检再同步。已有成稿、其他项目和非栏目记录保持不变，恢复旧版本时还须恢复对应技能。
