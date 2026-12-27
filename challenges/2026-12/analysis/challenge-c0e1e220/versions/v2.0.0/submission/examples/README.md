# 教学示例，数据为自造

在作品根目录运行 `python -B scripts/stat_case.py --case examples/demo_case.json --out demo --check`。

`demo_data.csv` 中 treatment 表示独立组别，response 是 mg/L 的读数，batch 是记录批次。本例约定每行一次独立抽样，无唯一键，NA 仅在分析字段中排除。同值行保留，同时比较按整行去重的结果。若批次本身才是独立单元，应按真实设计重新指定。

示意输出摘录（数字四舍五入）。22 行来源，1 行响应缺失，2 行与先前记录全同。21 行进入三组分析，每组 7 行。对照、低剂量、高剂量均值分别为 11.843、10.043、8.243 mg/L。单因素 F(2,18)=68.5953，p≈3.799×10⁻⁹，η²≈0.884，三对 Holm 校正后均有差异。对照减低剂量 1.80 mg/L，单对 95% CI [1.0938,2.5062] mg/L。没有设定应用阈值，不能仅据 p 判定实际收益。参见生成的 `demo/report.md`、`demo/pairwise.csv` 与 `demo/row_audit.csv`。

独立复核思路为从 CSV 按组排除 NA，用样本标准差和组内残差平方和计算 F。手动把输出中任一组的均值改错，重跑 `python -B scripts/check_result.py --result demo/result.json --out demo` 应报告不一致。
