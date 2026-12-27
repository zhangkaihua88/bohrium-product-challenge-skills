# 最小调用示例

## 输入目录中已有查询日志

[虚构案例](../examples/exports/case.json)带有独立文件 `prior.csv`、检索历史 `runs.csv` 和原始响应 `slice.json`。在 Skill 目录运行。第一条命令完成交付，第二条可用于独立回放。

```bash
python -B scripts/answer.py examples/exports run-demo
python -B scripts/answer.py examples/exports run-demo --check
```

示意输出摘自 `run-demo/result.json`。

```json
{"case_id":"canopy-demo","eligible_reference_count":3,"baseline_hit_refs":["T"],"added_reference_hits":["V"],"final_hit_refs":["T","V"]}
```

T 两次返回仍只计一次。V 在补检页有 DOI 解析器链接。P 在两份有限响应中均未返回，不能断言全库未收录。按 `findings.json` 的 `works` 可查看独立参考和实际命中坐标。

## 对照两种本地补检策略

示例使用虚构书目和虚构 DOI。参考集中有三篇合资格文献，留存书目有两篇参考文献和一条额外记录。B 只有摘要包含原词，C 在该本地书目表里未对齐。

在 Skill 目录执行以下命令。

```bash
python -B scripts/coverage.py freeze --manifest examples/manifest.json --root examples --out demo/reference-lock.json
python -B scripts/coverage.py run --manifest examples/manifest.json --root examples --lock demo/reference-lock.json --out demo/targeted
python -B scripts/coverage.py run --manifest examples/manifest.json --root examples --lock demo/reference-lock.json --out demo/declared --policy declared
python -B scripts/coverage.py check --audit demo/targeted/audit.json --root examples --manifest examples/manifest.json --lock demo/reference-lock.json --out demo/check.json
```

以下为示意输出节选。

```json
{
  "case_id": "synthetic-heat-pipe-demo",
  "baseline_eligible": 3,
  "baseline_confirmed_hits": ["A"],
  "targeted_supplement": "expand-field",
  "added_reference_hits": ["B"],
  "remaining_reference_omissions": ["C"]
}
```

两组各执行一次补检。通用扩词保留 1/3，扩到摘要后为 2/3。`audit.json` 可追到 B 的实际行、检索字段变化、C 的诊断与停止依据。示例输出字段用于讲解，实际案例要按照原始 `output_contract` 生成 `result.json`。
