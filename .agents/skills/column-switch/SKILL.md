---
name: column-switch
description: 栏目拔插。新增、停用、恢复、升级写作栏目时校验本地规则并同步飞书栏目配置和成稿视图。
---

# 栏目拔插

1. 用 git 检查工作区与待变更栏目。运行 `bash scripts/register.sh columns` 核对现状。先列出要变动的栏目、品牌、载体和视图。只处理点名的栏目。
2. 新增时在 `columns/active/<slug>/column.md` 写唯一 id、栏目名、品牌、平台、版本和协作方式，配套 `.agents/skills/write-<slug>/SKILL.md`、`references/<栏目名>.md`、`references/example.md`。参考现有栏目。修改规则先复制旧版本到 archive 并递增版本。停用将原目录原样移动到 `columns/archive/<slug>-v<版本>`，保留技能和历史指纹。恢复则移回。不得复用旧编号给不同栏目。
3. 先运行 `python -m pytest -q`。使用现有飞书环境执行 `python -m hm.column_switch` 只读预检。核对增删数量符合本次计划。同名冲突、残缺规范、字段不符或归属不清时停止，恢复本次文件变更。严禁打印凭证。
4. 在已授权的变更范围内执行 `python -m hm.column_switch --apply`。仅在 02 成稿库补建筛选栏目及状态为已定稿的已验证栏目视图、同步栏目配置，先回读再撤旧。只撤下登记过且仍匹配原配置的视图。禁止修改业务记录、用户视图、其他表、采集或预算，不执行建库或全量迁移。停用不会删除历史成稿。
5. 再做只读预检，确认增删为零，核对账号和平台。失败时先复查差异，回退本次目录变更并重跑预检与同步。报告仍未完成的变更。不得把部分成功报告为已完成。
