---
name: latest-literature-tracking
description: Track new literature, late imports, revisions, and notices across retained source snapshots. Use for fixed-window scholarly subscriptions, Crossref/Europe PMC or publisher evidence, snapshot comparison, and replayable local alerts.
---

# Latest literature tracking

Read the original research request, `/input/case.json`, the actual `task.md`, and relevant material files. Determine which clocks, collections, comparison windows, and output fields the case defines. Use the evidence scope selected by the case. In the Playground, all discovery is over retained materials. An organizer-local import establishes membership in that collection only.

## Run a case

1. Create `/app/work` and `/app/output`. Save an initial `/app/output/result.json` with the original `case_id`, the actual `output_contract` fields and honest partial values. Update it as evidence is verified. Inspect the input tree with `python3 -B /skills/weekly-skill/scripts/track.py inspect --root /input --out /app/output/input-inventory.json`. Read relevant files and follow references in the case and task. Get PDF evidence from actual pages with the available PDF text or rendering tool when the case requires it. Record page/section and collector access. A filename is only a locator.
2. Bind the research scope to the retained evidence. Write a small versioned mapping at `/app/output/replay-manifest.json` using [the manifest interface](references/interface.md). A compatible supplied manifest can be used directly. Record exact supplied query text and returned pages. Scope each retained local query by sources and explicitly chosen terms. If the case calls for reference search or query iteration, run `discover` using actual catalogs and located directed edges. Compare query changes on the same scope and explain additions, exclusions, overlaps, and unreachable targets. Give a reason and source location for relevance, quality, and conflict decisions requiring study context.
3. Build the baseline and each requested window from the original material. Preserve local import or change evidence, source timestamps, published dates, and snapshot observations in their actual roles. Capture all source outcomes, including missing sources, zero pages, access failures and incomplete results. Run the snapshot comparison and retain the full ledger. Use explicit retained relation evidence to join editions and route status notices to the referenced work. Keep ambiguous identities and status claims under review. If the case has only a previous and current local membership set, use `mode: state` and assign `state_basis: local_import_state` only when the case establishes that meaning. If the case lacks a baseline, surface unverified first sightings and state the affected coverage.
4. Project verified results into the exact original `output_contract` at `/app/output/result.json`. Read every required name, nesting, and type. Include case ID, prioritized candidates with the requested metadata and evidence, concrete change and reminder decisions, exact window/query/source identifiers and a clear coverage/status summary. Carry citation edges, query comparison, quality decisions, and uncertainty when requested. Reference the relevant ledger location for each result. Use actual `null`, empty arrays, or explicitly qualified partial values consistent with the contract. A missing input, an empty complete result, and a failed run have different meanings.
5. Reread `result.json` and compare its totals with the source rows, work groups, and events. Run the `check` command and manually verify any contract constraints that it cannot parse. Include evidence locators and prioritized open questions in the result rather than leaving them only in the chat.

```bash
PY=/skills/weekly-skill/scripts/track.py
python3 -B "$PY" discover --manifest /app/output/replay-manifest.json --evidence-root /input --out /app/output/discovery-ledger.json
python3 -B "$PY" replay --manifest /app/output/replay-manifest.json --evidence-root /input --state /app/work/subscriptions.sqlite --out /app/output/tracking-ledger.json
python3 -B "$PY" check --case /input/case.json --result /app/output/result.json --out /app/output/contract-check.json
```

Use `discover` when query or graph evidence is relevant. Start from the short CLI summaries for result projection. The ledgers retain the full row and evidence detail. For supported CSV, JSON or JSONL input, the mapping can reference the source file and preserve its checksum. Map unfamiliar structures from their actual fields. Provide explicit field locations when transcribing paper, status, graph, or import evidence. An unparsed source stays visible with its failure and retriable window. Deliver verified partial results if a helper fails.

The engine writes a local reminder queue. Report its state as queued, suppressed, or ledger-only. External notifications and schedules require an authorized caller. See [the interface and repeatable demo](references/interface.md) for adding, pausing, resuming, inspecting, and replaying a subscription.
