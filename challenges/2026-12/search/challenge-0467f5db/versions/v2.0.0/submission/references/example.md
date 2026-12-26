# 最小调用示例

示例中的三篇文献与 DOI 均为虚构。参考和检索数据分开保存在 [清单](../examples/manifest.json)，[案例](../examples/case.json)只声明输出与预算。以下命令在 Skill 目录运行。

```bash
python -B scripts/caseflow.py run --root examples --out demo
python -B scripts/caseflow.py check --root examples --out demo
python -B scripts/coverage.py run --manifest examples/manifest.json --root examples --lock demo/reference-lock.json --out control --policy declared
python -B scripts/coverage.py check --audit control/audit.json --manifest examples/manifest.json --root examples --lock demo/reference-lock.json --out control/check.json
```

下面为 `demo/result.json` 的示意节选。

```json
{
  "case_id": "synthetic-heat-pipe-demo",
  "eligible_reference_count": 3,
  "baseline_hit_refs": ["A"],
  "final_hit_refs": ["A", "B"],
  "confirmed_gain_fraction": 0.3333333333333333,
  "supplement_queries_used": 1,
  "stop_reason": "supplement_budget_used"
}
```

A 的标题匹配。B 位于目录第二行，只有摘要含原词。最早也要排在 A 之后。`control` 扩至摘要却只取第一行，重复 A，净增为零。`demo` 选用允许取前两行的补检，B 的 DOI 与独立参考表相符，净增一篇。C 在已声明完整的本地目录中缺少对齐记录，列为残余。实际任务只执行获准的一组，额外的对照运行限独立测试。

查看 `demo/audit.json` 的 `supplement.plan_evidence` 可核对排位边界，`demo/summary.json` 的 `recovery_evidence` 给出 B 两侧坐标。若自行删改结果的命中列表，再运行第二条命令，回读将报告不一致。
