# 选题与查证命令

```bash
python -m hm today
python -m hm brief > runtime/今日情报.json
python -m hm list 选题库
python -m hm propose --file runtime/提案.json
python -m hm select 选题编号
```

`today` 用于开工。展开研究时，`brief` 提供 `items` 与 `feedback`。需要登记提案时，写入 UTF-8 JSON 数组，每批最多五项。作者选定后可登记命令 `select`。

| 字段 | 约束 |
| --- | --- |
| 题目、评测 | 字符串，题目体现评测名 |
| 情报编号 | 多个编号用英文逗号分隔 |
| H、K、R | 1–3 的整数，分别评估有趣、知识、共鸣 |
| 理由 | 字符串，交代评分依据及证据缺口 |
| 黄毛切入角度 | 可选字符串，说明选题想回答的问题 |
| 栏目 | 可省略。栏目在制作阶段定稿 |
