---
name: research-coverage-audit
description: Audit literature retrieval coverage against a frozen independent known set. Use for missed papers, evidence-bound query diagnosis, citation chaining, supplementary-query gains, and organizer-local collection changes.
---

# 检索覆盖率与遗漏分析

Read the original `/input/case.json` and `task.md`. Apply the requested research scope and query budget to the actual supplied materials. Use the independent known set for coverage and the supplied query pages, catalogs and citation graph for retrieval evidence.

## Run and verify

```bash
PY=/skills/weekly-skill/scripts/caseflow.py
python3 -B "$PY" run --root /input --out /app/output --work /app/work
python3 -B "$PY" check --root /input --out /app/output
```

Start with `run`. It writes an early `result.json`, binds explicit case roles and replays the selected queries, then projects verified claims to the original output contract. Read `case-status.json`, `case-check.json` and any case-required evidence or uncertainty. The final `result.json` must use the original case ID and fields. Check the exact original task requirements when deciding which source, quality, and bibliographic evidence to include.

- If status is `needs_binding`, use the generated shape inventory and actual files to make a short `/app/work/manifest.json` and rerun with `--manifest /app/work/manifest.json`. Read relevant PDF pages with the provided reader where required. Bind explicit query, field, window, response, citation, and import evidence with real locations. Keep the supplied reference basis and eligibility, including excluded and unresolved entries. See [case roles](references/caseflow.md) and [manifest fields](references/interface.md).
- If status is `needs_projection`, use the exact native field names and types. Add case-specific facts with evidence or populate a pointer map and run `project --map /app/work/result-map.json` with the same input/output flags. Pass that map to `check`. Use `baseline_omissions` for original omissions and `residual_omissions` for cases still unresolved after the supplement. The readback compares derived facts and names fields requiring manual evidence review.
- To design a supplement, inspect the actual blockers or run `--baseline-only` for a checkpoint. Add a case-permitted field, term, window, source or directed citation variation. `local_repair` can generate bounded catalog variants when the original case gives the permitted fields or publication bounds. For a later citation hop, use actual newly confirmed parent hits and retained directed edges. Read each selected query and new work IDs from the executed ledger.

Report unavailable, empty, malformed, partial, and restricted evidence in their actual roles. Keep organizer-local membership dates and changes scoped to the named collection. Preserve uncertain identity or version evidence for review. An independent known record needs retrieved evidence before it contributes to the numerator. Keep the generated reference lock, manifest, audit, matrix and result as editable artifacts. Python 3.10+ standard library is sufficient for the replay. [Method and limits](references/method.md) · [Minimal example](references/example.md)
