# 制作命令与稿件格式

```bash
python -m hm plan 选题编号 --mode 快速 --platform 小红书 --column 跑分周榜
python -m hm plan 选题编号 --mode 深度 --platform 公众号 --column 跑分背后的钱 --account wx
python -m hm decide 选题编号 --file runtime/决策.json
python -m hm proof 选题编号 --platform 小红书 --file runtime/稿件.json
python -m hm derive 母作品编号 --title 新题名
python -m hm cloud 作品编号
python -m hm cloud 作品编号 --url 云端文档URL
```

`plan` 为只读操作，返回轻量规范和写作资料。账号可省略，可用 `xhs` 或 `wx`。`decide` 读取 UTF-8 JSON 对象，字段均为字符串，依次是「制作模式」「栏目」「平台」「黄毛切入角度」「核心观点」「入选素材」「行文大纲」「下一步」。`cloud` 只读取云端内容到本地。需要按旧入口获取写作资料时，可用 `python -m hm brief --topic 选题编号 --platform 小红书`。

运行 `python -m hm columns` 获取本次可选的栏目，按需读取所选栏目的完整规范。执行 `proof` 在本地试排，生成预览、核稿单和「云稿底稿.md」，不写入飞书。只在用户同意登记稿件后用 `draft`。更新已有云文档始终由作者手动完成，见[云端定稿](../../../../docs/云端定稿.md)。

稿件为单个 UTF-8 JSON 对象。除 `facts` 外，各值为字符串。

- 标题、备选标题。主标题突出评测，两条备选标题各占一行。
- 测什么、谁测的、和谁比、现实里等于什么、可信吗。小红书每答最多 150 字。
- 正文。
- 出处。列出核验用公开原始链接，每条一行。
- `facts`。逐条登记「结论」「情报编号」「原文摘录」。结论逐字取自标题、备选标题、五问或正文。情报编号取自选题资料。摘录逐字取自该条情报的标题、摘要、评测、发布时间或跑分记录，对应链接列入出处。旧稿可省略 `facts`。

仅在用户明确要求导入线上稿或创建飞书文档时，分别使用 `python -m hm draft 选题编号 --platform 小红书 --file runtime/稿件.json` 或 `python -m hm doc 作品编号`。已有作品可用 `python -m hm preview 作品编号` 生成预览及核稿单，逐项核对数字和英文模型名称。发布前由用户核实完整结论及证据。
