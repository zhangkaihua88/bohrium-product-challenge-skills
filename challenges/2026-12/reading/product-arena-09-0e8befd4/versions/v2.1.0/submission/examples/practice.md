# Practice set for atomic assertions

All sources and values below are invented for practice. Each row gives one candidate, a short source fragment, and the expected annotation decision. In a case, use the actual file, scope, and locator.

| ID | Source fragment | Expected assertion or review outcome |
| --- | --- | --- |
| 01 | At 25 °C, coating C cut the mass loss of alloy A by 12% versus bare A and increased its reflectance by 3 percentage points. | C-coated A has 12% less mass loss than bare A at 25 °C. Keep this endpoint as one comparative assertion. |
| 02 | Same fragment as 01. | C-coated A has 3 percentage points higher reflectance than bare A at 25 °C. Preserve percentage points as the unit of change. |
| 03 | At 80 °C, mass loss of coated and bare A was comparable within the measurement uncertainty. | At 80 °C the reported comparison is inconclusive within measurement uncertainty. Retain a distinct scope from 01. |
| 04 | A 28 m link showed a mean latency of 1.8 ± 0.2 ms (mean ± SD, n=8). | The 28 m link has mean latency 1.8 ± 0.2 ms, with SD and eight trials indicated. |
| 05 | No outage occurred in eight 10 min tests. | Zero outages were observed across eight 10-minute tests. |
| 06 | The eight tests resumed after a firmware update. No old firmware values were retained. | A before–after outage comparison is unreported. Record the absent old-firmware data in uncertainty. |
| 07 | Measured resistance fell as temperature rose from 290 K to 310 K. | Resistance is inversely associated with temperature over 290–310 K in the measured setup. |
| 08 | The authors suggested that thermal expansion could contribute. | Attribute thermal expansion as the authors' hypothesis. |
| 09 | The model predicted 74% energy retention at day 7. The experiment found 69%. | The model predicts 74% retention at day 7. |
| 10 | Same fragment as 09. | The experiment measured 69% retention at day 7. |
| 11 | Table 1 header: tracer fraction (%). Row C: 0.12. | C has tracer fraction 0.12%. Cite the header and row as separate fragments if needed. |
| 12 | Table 1 header: tracer fraction (%). Row D: —. Footnote: —, not measured. | Tracer fraction for D is unmeasured. Preserve the footnote and report the missing measurement. |
| 13 | Figure 2 caption: solid trace = F; dotted trace = G. Panel b shows the peak of F near 8 Hz. | F's peak is approximately 8 Hz in panel b. Cite legend plus panel and identify the visual reading. |
| 14 | Log A reports the same specimen at 21 °C with length 50.2 mm; log B reports 51.2 mm at 21 °C. | Record the two source-specific values and flag their unresolved disagreement. |
| 15 | Log A reports specimen X at 21 °C with length 50.2 mm; log B reports specimen Y at 21 °C with length 51.2 mm. | Preserve specimen identity. An inter-specimen difference can be computed with both sources if requested. |
| 16 | Table 3 gives 110 kPa for group J. The appendix gives 110 kPa again for the same conditions and source dataset. | Link both anchors to one scoped assertion. |
| 17 | The abstract reports a rate of 4%; the methods define the denominator as failures per 100 launched runs. | Cite rate and denominator together for the scoped assertion. |
| 18 | Rev. 1 reports an angle of 48°. Rev. 2 explicitly corrects the same result to 45°. | Record the correction and cite both versions. Use 45° when asked for the corrected value. |
| 19 | p = 0.18 for the prespecified difference test at α = 0.05. | The test did not detect a statistically significant difference. Leave equivalence unresolved. |
| 20 | Appendix C is referenced by the paper but absent from the supplied material. | Record the missing source and the intended appendix location. Withhold the claimed appendix value. |

## Reproduce the runnable example

Run from the Skill root. The example output shown below is illustrative and describes only `examples/lab-note.md`.

```sh
python -B scripts/case_run.py prepare --input examples --work work/example --sources lab-note.md
python -B scripts/case_run.py finish --input examples --work work/example --draft examples/draft.json --out work/example-output
python -B scripts/case_run.py check --input examples --work work/example --draft examples/draft.json --out work/example-output
```

Expected summary fields include `"case_id":"example-cooling-plate"`, `"status":"success"`, and `"assertions":{"supported":1}`. The evidence anchor resolves to line 5. The uncertainty points to the explicit exclusion on line 6. The original case contract remains in force when this example is replaced by a supplied case.


## 复核同一对对象的不同指标

用上文练习格式为两条虚构结果各写一条比较。原文为“负载固定时，甲的延迟低于乙，甲的内存占用低于乙。”两条记录的 subject 为甲，relation 为 lower_than，object 为乙，scope 都写负载固定。分别写出包含单一指标的完整 statement，并给不同的 targets。分别引用“甲的延迟低于乙”和“甲的内存占用低于乙”，另附共同条件。两项应有不同 ID，复制第一条再跑应只合并这条副本。

复核公开光学材料时，使用自备的 [NIST TN 1715 原件](https://nvlpubs.nist.gov/nistpubs/TechnicalNotes/NIST.TN.1715.pdf)。在准备好实际输入后执行同一入口 table --source paper.pdf --page 12，文件名换为本地副本名。选 SRM 930 的 10% 和 30% 滤片。页内第一张表的第 5、6 列和第二张表末列分别比较，每次只取一列，给前者标 subject、后者标 comparator。统一 scope，仅以不同陈述和目标区分指标，knowledge 标 inferred。应恢复三条独立结果与六个单元格，交换任一关系方向应触发复核。数值限该报告的示例，保留结论段对未来变动的说明。
