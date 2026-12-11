# Minimal example (EXAMPLE ONLY — synthetic data, not a test case)

`demo_case.json` + `demo_data.csv` show the input shape and one complete call.
The data are invented for teaching: three treatment groups with a real zero
trend, one exact duplicate row and one `NA` value.

Run it:

```bash
SKILL_DIR="${SKILL_DIR:-/skills/weekly-skill}"
python3 "$SKILL_DIR/scripts/stat_case.py" \
    --case examples/demo_case.json --out examples/demo_output --work examples/demo_output
```

`demo_output/` (also EXAMPLE ONLY) contains:

- `result.json` — every contract field resolved (`missing_required: []`), including
  `descriptive_statistics`, `test_results`, `effect_size`, `confidence_intervals`,
  `assumptions`, `interpretation`, `sources`, `uncertainty`, `anomalies`, `change_log`.
- `cleaned.csv`, `code/`, `run-manifest.json`, `independent-check.json`.
- `figures/fig1.svg` (text) + `fig1_caption.txt`. PNG/PDF are omitted because the
  submission package accepts text files only.

Expected shape (values are illustrative, not a formal result): the response falls
from Control to High dose, one-way ANOVA is significant, η² is large, and the
`NA` row plus the duplicate are reported in `duplicates`/`missing_values` without
being removed.
