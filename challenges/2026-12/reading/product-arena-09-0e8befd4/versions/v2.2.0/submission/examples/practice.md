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

## Reproduce the reader example

From the Skill root, run the following using Python 3.10+. This creates one illustrative answer from the invented plate note. The example uses source-literal quotes and preserves the untested temperature in uncertainties.

```sh
python -c "from pathlib import Path; import shutil; Path('work').mkdir(exist_ok=True); shutil.copyfile('examples/draft.json','work/result.json')"
python -B scripts/reader.py bind --input examples --result work/result.json
python -B scripts/reader.py query --input examples --result work/result.json --where knowledge=observed --where "scope.inlet=20 °C"
```

Illustrative output has matches equal to 1, subject Plate K, quantity 32.0 W and SD 0.5 W. Its source slice reproduces line 5 of the note. Changing the inlet filter to 60 °C returns no measured assertion. The note explicitly says why in line 6.

## Optional TriG example

Run from the Skill root. The example output shown below is illustrative and describes only `examples/lab-note.md`.

```sh
python -B scripts/case_run.py prepare --input examples --work work/example --sources lab-note.md
python -B scripts/case_run.py finish --input examples --work work/example --draft examples/draft.json --out work/example-output
python -B scripts/case_run.py check --input examples --work work/example --draft examples/draft.json --out work/example-output
```

Expected summary fields include `"case_id":"example-cooling-plate"`, `"status":"success"`, and `"assertions":{"supported":1}`. The evidence anchor resolves to line 5. The uncertainty points to the explicit exclusion on line 6. The original case contract remains in force when this example is replaced by a supplied case.
