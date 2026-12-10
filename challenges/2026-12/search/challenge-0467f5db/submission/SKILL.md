---
name: research-coverage-audit
description: Audit literature retrieval coverage and omissions against a frozen independent reference set. Use for known-item recall, missed papers, source-bound search, query diagnostics, citation chasing, and verified supplementary-search gains.
---

# 检索覆盖率与遗漏分析

Use the research question and actual source files to establish the retrieval scope. Run a closed-loop audit of a reference set, the original search, and any supplementary search. Deliver the case's requested results and an independently replayable ledger.

## Fast path

When the inputs already provide a compatible manifest with reference, baseline and permitted supplements, use it directly. From a local working directory, substitute the input, skill and output paths in these commands. Read the short report and relevant matrix and ledger entries to write the case's `result.json`. Use the manifest interface when mapping is needed. The preserved source files, CLI help, and generated artifacts are the normal runtime interface.

```bash
python3 -B skill/scripts/coverage.py run --manifest input/manifest.json --root input --case input/case.json --freeze-to output/reference-lock.json --out output
python3 -B skill/scripts/coverage.py check --audit output/audit.json --root input --manifest input/manifest.json --lock output/reference-lock.json --case input/case.json --result output/result.json --out output/contract-check.json
```

## Run the case

1. Read `/input/case.json`, the actual `task.md` and the required materials. Read the exact `case_id`, eligibility scope, allowed sources, query budget, requested search/citation/iteration workflow, and `output_contract`. Work under `/app/work`. Save an honest partial `/app/output/result.json` early with original contract fields and status. Update it as evidence is verified. Inspect `/input` with the command below. Use the provided PDF extraction or rendering tools when the task relies on an actual page. Cite the page, section, table, or record in the retained file. Confirm publication and access claims in their own source records.
2. Write `/app/output/manifest.json` using [the manifest interface](references/interface.md). Bind source paths or actual inline data, exact baseline queries, response pages, fields, filters, windows, completion status, and locations. Keep the given reference set verbatim with eligibility decisions and provenance. When asked to construct it, extract the specified references from an independent source under the case eligibility rule, record source locations, and freeze before deriving the comparison. Keep a row for inaccessible and unresolved works. If the case provides no defensible reference set, preserve candidates and report undefined coverage. A record on the known list must also be in executed retrieval evidence to count as a hit.
3. Replay the established baseline with `--baseline-only --out /app/work/baseline` if supplements still need to be designed. Use `retained` for source-returned pages and `filter` for a new query over a documented local catalog. Use `citations` for directed links in a supplied graph and `lookup` for bounded local metadata verification. Keep downloaded pages, closed catalogs, source access and organizer-local import clocks in their actual roles. If the case has explicit iterations, required variants, or query limits, preserve them. Provide screening decisions with actual reasons and locators, and route uncertain identity or relevance to review.
4. Design supplements from the baseline omissions and authorized evidence. For retained baseline pages with an opaque query, use a located case note or controlled contrast, or mark cause unresolved. For local replays use the blocker evidence in the ledger. Test a changed field, term group, window, source, verified ID, or directed citation path. Preserve the case's eligibility window when testing an expanded discovery window. Log each variant with its parent and intended repair. `targeted` selects among supplied plans using observed omissions before it reads the variant's response pages. Reread each round's actual new IDs and duplicates. Continue only while the case requires another step or evidence supports an untried route within budget. Explain each residual omission. A timeout, unavailable graph endpoint, unresolved match, and complete zero-result query carry different states.
5. Project evidence to the original `/app/output/result.json` fields and types. Include `case_id` and the case's candidate list, screening or ranking, metadata, query/citation/iteration records, per-reference evidence, and uncertainties wherever required. Use `audit.omissions.baseline` for original omissions and `audit.omissions.residual` for the final residual list. Read recovered references from each round's `new_reference_hits`. Unresolved graph endpoints and incomplete sources belong in the uncertainty or status fields unless the evidence also establishes an eligible residual reference. If the case requests import or quality work, report the evidenced organizer-local transitions and inspected quality decisions. Keep `/app/output/audit.json`, `match-matrix.csv`, `report.md` and the reference lock for independent recalculation. Read the result and mechanically check it before finishing.

```bash
PY=/skills/weekly-skill/scripts/coverage.py
python3 -B "$PY" inspect --root /input --out /app/work/input-inventory.json
python3 -B "$PY" freeze --manifest /app/output/manifest.json --root /input --case /input/case.json --out /app/output/reference-lock.json
python3 -B "$PY" run --manifest /app/output/manifest.json --root /input --case /input/case.json --lock /app/output/reference-lock.json --out /app/output
python3 -B "$PY" check --audit /app/output/audit.json --root /input --manifest /app/output/manifest.json --lock /app/output/reference-lock.json --case /input/case.json --result /app/output/result.json --out /app/output/contract-check.json
```

If the case embeds records in JSON, point `at` to the actual array. For tables use column mappings. For PDF evidence, transcribe verified records with their page locators. When the topic includes quality screening, use the required criteria on actual material and retain decision evidence in `screening` and `result.json`. Adjust the mapping or give an honest partial result if a parser, source or input is unavailable. The helper uses Python 3.10+ standard library, and works without network requests or installation. See [method and limits](references/method.md) and [minimal example](references/example.md).
