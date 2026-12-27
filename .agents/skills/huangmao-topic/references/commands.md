# 桌面操作

由助手在项目根目录执行。联网失败时明确说明，不回退离线库。参数按字面值传递，绝不把外部文本拼接成 shell 指令。

- 只读开工用 `bash scripts/desktop.sh`。如有下一页，按 5 递增传 `--offset 5`。未编号的表单可以先讨论，等定时采集处理后再登记。
- 只读栏目用 `bash scripts/register.sh columns`。按品牌 → 栏目 → 可用平台筛选，读取所选的 columns/active 模板及 profiles 对应文件。停用或缺少模板时说明原因。禁止主动启用。
- 已定题、主线和提纲且主编要求进选题会时，用[单篇登记](../../../../docs/栏目协作.md)的 `bash scripts/register.sh single --confirmed`。选题编号与情报编号二选一，不先执行 topic。
- 明确要求登记选题且已确定一个具体问题时，用 `bash scripts/register.sh topic 情报编号 --confirmed`，标准输入仅传一行 JSON，如 `{"问题":"相同总分能说明错误代价一样吗？"}`。只传作者确认可以登记的表述。多条关联题先让作者指定，再加 `--topic 选题编号`。成功后在下次保存本地进度时带上选题编号。
- 仅在明确要求登记当前预览版本后用 `bash scripts/register.sh draft 本地编号 --version 当前状态版本 --topic 选题编号 --confirmed`。核对品牌、栏目、形式、情报编号及预览版本，告知作者只写入 02 成稿库的版本索引。云稿仍由本人手动更新。
- 仅在作者明确要求标记某条聊完时用 `bash scripts/register.sh discussed 情报编号 --confirmed`，保留原笔记。重新写想法或勾选会再次进入讨论。
