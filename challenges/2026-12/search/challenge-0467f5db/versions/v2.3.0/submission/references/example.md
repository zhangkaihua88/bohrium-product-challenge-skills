# 最小调用示例

## 跨库重复与新增

[云底观测案例](../examples/case.json)只含虚构书目、标识与响应。从 Skill 目录运行。

```bash
python -B scripts/coverage.py run --root examples --case examples/case.json --out cloud
python -B scripts/coverage.py check --audit cloud/audit.json --root examples --manifest cloud/manifest.json --lock cloud/reference-lock.json --case examples/case.json --result cloud/result.json --out cloud/check.json
```

示意结果中 `baseline_hit_refs` 是 [X]，`added_reference_hits` 是 [Y]，`final_hit_refs` 是 [X,Y]。X 初检只返回 PMID，补检又以 DOI 返回，仍只计一次。Y 有补检返回行和独立对照证据。Z 即使存在于对照表中，也不能当作检索命中。最终确认覆盖 2/3。

## 另一示例 · 本地字段扩展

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
