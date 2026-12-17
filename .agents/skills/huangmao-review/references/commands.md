# 数据与命令

```bash
python -m hm list 复盘
python -m hm review --window 30天
python -m hm review --csv runtime/回填.csv
```

查看已有报告用 `list`，刷新报告或导入数据时分别用对应的 `review` 命令。发布满 24 小时与 7 天后按「发布编号」分别回填。缺数据留空，核实为零再写 0。参见 [统计口径](../../../../docs/复盘.md) 和 [CSV 示例](../../../../examples/数据回填.csv)。
