# Rank by a case-defined metric

Use this option when the case ranks eligible works by one explicitly defined metric. Set a single `rank_metric` at the top level of the assessments object. Attach evidence to each eligible occurrence that reports the specified measurement. Leave the existing relevance criteria and version rules in place.

```json
{
  "rank_metric": {
    "label": "Mean flexural strength (MPa)",
    "formula": "reported_mean",
    "direction": "desc",
    "unit": "MPa",
    "unit_scales": {"GPa": "1000"},
    "cutoff": {"op": ">=", "value": "83.00"}
  }
}
```

Add a `measurement` object to each applicable assessment. In this synthetic example the reported mean is 86.20 MPa and the uncertainty is 0.35 MPa.

```json
{
  "measurement": {
    "value": {"pointer": "/abstract", "quote": "86.20 ± 0.35 MPa"}
  }
}
```

- `value` uses a single reported amount. `reported_mean` also accepts a complete central value and spread written with `±` or `+/-`. Check that the original text identifies the central value as the requested statistic. A range alone supplies no mean.
- `reduction_pct` needs a second `baseline` anchor using the same evidence format. The score is `100 × (baseline − value) / baseline`. Confirm the operands refer to the same requested condition and the baseline is positive.
- Use `asc` or `desc`. Choose the native comparison unit or `""` for dimensionless quantities. Provide exact positive scale factors only for equivalent units. Cite a complete amount and unit as it appears in its original field or bounded excerpt. Record the source of any conversion beyond the supplied scales in the native audit.
- Omit `cutoff` when the task has none. Operators are `>=`, `>`, `<=` and `<`. For `reduction_pct`, use percentage units for the cutoff. Decimal strings preserve the stated precision. The helper compares exact values and outputs an integer or a reduced fraction as text for audit. Format the displayed number after making the selection.
- A result can use comparable observations from reconciled copies of the selected edition. Conflicting same-edition observations and missing measures go to `metric_review_keys`. Other editions keep their own measurements. A result outside the cutoff stays in the full ledger with `outside_cutoff` status and does not take a shortlist slot.
- The helper applies the metric before any generic priority. Use `tie_break_order` for the case's secondary order and `--include-ties` when cutoff ties should all be included. In the comparable groups `rank` is the ordered position and `rank_metric.shared_rank` reflects exact equal metric values. Project the field specified by the case.

The source check establishes the amount, candidate and location. Confirm the statistic, population, method and observation conditions yourself. For an alternative formula, an offset conversion or a rule that changes which edition represents a work, apply the specified rule to verified source records and check that projection directly.
