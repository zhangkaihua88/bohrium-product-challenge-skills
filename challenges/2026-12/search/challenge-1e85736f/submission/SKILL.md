---
name: latest-literature-tracking
description: Track new literature, late imports, versions, and notices across retained source snapshots. Use for literature subscriptions, case-bound search iterations, citation paths, and auditable local alert digests.
---

# Latest literature tracking

Read the actual case, task, and retained sources. Attribute newness to the declared local collection and clock. Keep publication, local import, and metadata change separate.

## Run a case

1. Read `/input/case.json` and the actual task. If the case declares a compatible manifest, use it directly. Otherwise inspect only needed sources and make a small [replay mapping](references/interface.md) under `/app/work`. Use raw relative file paths and JSON pointers for nested records. Preserve query text, returned pages, local import times, source errors, and directed references. Use `mode: state` for comparable prior/current membership snapshots. Record the membership scope, and read any required PDF or publisher evidence at the actual page or section.
2. Run the engine once. It saves an early result and writes complete event lists, candidate decisions, query comparisons, and evidence checks. Use the actual input root. Keep work state under `/app/work` and deliverables under `/app/output`.

```bash
PY=/skills/weekly-skill/scripts/track.py
python3 -B "$PY" case --case /input/case.json --work /app/work --out /app/output
```

Add `--manifest /app/work/mapping.json --evidence-root /input` for an explicitly mapped case, and `--bindings` when the case supplies a compatible projection. Use `inspect --root /input --out /app/work/inventory.json` when the layout is unclear. It lists paths and JSON shapes. Use those shapes to select the actual row pointer, verify the original field values, and make the mapping. Prefer the compact command result and specific fact or ledger paths. The output files contain all events.

3. Check the actual `output_contract`, especially custom nested fields. If the contract uses other names or structure, map the verified facts with [output bindings](references/interface.md#case-output-bindings). Apply study judgement on relevance, quality, exclusions, and source limitations, with an original record or page locator. Use partial values the contract permits, and state the affected fields and sources.

```bash
python3 -B "$PY" project --case /input/case.json --facts /app/output/case-facts.json --bindings /app/work/bindings.json --out /app/output
python3 -B "$PY" check --case /input/case.json --result /app/output/result.json --facts /app/output/case-facts.json --bindings /app/work/bindings.json
```

Omit `--bindings` for direct projection. For a manually extended result, inspect the new claims and use `check` for the contract. Review both the contract and source-location checks before treating the case as complete.

## Decide from retained evidence

- Query membership from a retained response and lexical replay are separate workflows. Record exact scope and compare iterations under the same scope. Use located directed graph edges for references and citing results. Report missing endpoints and conflicting metadata with their alternatives.
- Preserve failed sources and positive rows for which the capture was incomplete. Compare each completed source to its own watermark. A baseline labelled complete needs actual compatible coverage. Distinguish uncertain time, edition, source status, and absence.
- Distinguish new local imports, delayed imports, version updates, and supported notices. Cite the prior edition when declaring an update. Review weak links and disputed notice targets. Digests record local queue decisions and the reasons for suppression or deferral.
- For unsupported source or contract shapes, preserve a partial result with every verified fact and report the missing material or binding. See [the interface](references/interface.md) for replay, add, pause, resume, and viewing saved state.
