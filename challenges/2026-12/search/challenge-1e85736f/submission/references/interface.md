# Retained evidence and subscription replay

Version 1.0.0. Requires Python 3.10+ and SQLite from the Python standard library. Optional `jsonschema` checks nested JSON Schema constraints when the environment has it. The interface takes UTF-8 JSON using a case manifest, and JSON, JSONL, CSV or TSV for retained rows. Use offsets or UTC for portable examples. An IANA zone requires the system time-zone database or the Python `tzdata` package. In Harbor use the supplied tools for the original PDF or publisher pages that are material to the result.

## Manifest

The runtime manifest is the replay mapping. Preserve its input paths, fixed configuration, field mappings, query criteria, source outcomes and manual decisions with evidence. A source path is relative to `--evidence-root`, which defaults to the manifest's directory. File-backed snapshots store a SHA-256 of the raw file. Inline records stay in the manifest. The `manifest#/` prefix identifies a JSON Pointer within the retained replay manifest. Other file locators use JSON Pointers or CSV/TSV line numbers. For PDF and HTML-derived evidence set `locator` and per-field `field_evidence` to actual page, field, or section positions. Make the mapping version explicit with `mapping_version`.

| Object | Fields and meaning |
| --- | --- |
| Manifest | `case_id`, `subscription`, optional `baseline`, and `windows`. For query replay add `catalogs`, `queries` and optional `edges`. |
| `subscription` | `id`, `topic`, `sources` are required. Add `timezone` (default UTC), `lookback_hours` (default zero), `criteria`, query scope and `schedule` (documentary), and optional `alert_types`. Reuse the same ID for the same configuration. |
| `baseline` | `as_of`, `complete_sources`, `snapshots`, and an evidence `locator`. Include prior positive rows even when complete coverage is unavailable. Declare coverage only for a comparable prior source scope. An explicit empty baseline has zero rows and retained coverage evidence. |
| Window | `id`, `start`, `end`, `snapshots`, and optional `queries` with supplied query provenance. Use sequential, non-overlapping scheduled windows. Status records successful, incomplete, and unresolved cases. |
| Snapshot | `source`, `status` (`ok`, `complete`, `empty`, or an explicit issue), `mode` (`delta` or `state`), `records` and/or `files`. Add `locator`, `query` or `query_ids`, `captured_at`, `pages`, `reason`, `retry_after`, `coverage_start` and `coverage_end`. Omitted coverage bounds use the nominal window. For full prior/current membership of an organizer-local import register use `state_basis: local_import_state`. For a failed or truncated fetch record the actual outcome and leave the source incomplete. |
| File reference | A path string or `{"path":"raw.json","pointer":"/payload/items","field_map":{"imported_at":"/local/imported_at"}}`. Common Crossref and Europe PMC JSON shapes are recognized. Explicit JSON pointer paths address custom lists or single rows. Field maps use original names or relative JSON Pointers. |
| Row | Bibliographic `source_id`, `doi`, `pmid`, `pmcid`, `arxiv_id`, `title`, `authors`, `venue`, `kind`, `version`, `publication_date`. Map `imported_at` and `modified_at` only from the relevant documented local evidence. Use `import_basis`, `observed_at`, `locator`, `url`, `selection` (`include`, `exclude`, `review`), `selection_reason`, `access`, `quality_flags`, `field_evidence` as applicable. Represent an explicit edge as `{"type":"has-preprint","target":"10.…","id_type":"doi","locator":"crossref.json#/message/relation/has-preprint/0"}`. |
| Catalog and queries | A catalog uses a source and row/file references. Each query describes `id`, optional `iteration`, `reason`, `sources`, `fields`, `must` (each phrase or OR group must match), `any` (at least one if supplied), and `exclude`. A graph query also sets `seed_ids` and `direction` (`references`, `citing`, `both`). Supply `edges` as `{"from":"doi:…","to":"doi:…","locator":"graph.csv#line=8"}`. |

Retain the true snapshot schema and source scope when mapping. Crossref publication, deposit, and indexing dates carry different meanings. Europe PMC's index and publication dates stay in their own fields. Direct import timestamps in the replay schema describe the local feed being compared. Make the clock authority explicit. A date-only import is a civil-day interval. The engine holds it for review if only part of that day is inside the relevant window. A state comparison can bound an observation without assigning an exact timestamp. [Crossref date filters](https://www.crossref.org/documentation/retrieve-metadata/rest-api/rest-api-filters/) · [Europe PMC search syntax](https://europepmc.org/searchsyntax)

The retained query runner evaluates normalized lexical phrases over the selected fields, documents which terms hit, and returns candidate ranks with the source locator. Replaying two query recipes exposes both selections and missed terms. It follows only located, directed one-hop edges, returns missing endpoint metadata separately and excludes citation counts and unsupported graph directions. Use direct domain evidence for context-based relevance, study quality and disputed metadata.

## Identity and notification rules

- Normalize DOI, PMID, PMCID, arXiv base identifiers and source-local identifiers. Strong identity assertions and explicitly directed version relations form a work group. Edition records preserve their own DOI, type, date and version. Conflicting identity claims or weak title-and-lead-author candidates go to review. Record identifiers, identity evidence, dates and missing fields for each row. [Crossref relations](https://www.crossref.org/documentation/schema-library/markup-guide-metadata-segments/relationships/) · [arXiv identifier and version guidance](https://info.arxiv.org/help/arxiv_identifier.html)
- Compare against the retained baseline and work history. Use half-open UTC windows with the original times retained. A complete source advances its watermark to the window end. On timeout, 429, access failure, parse errors, truncation or missing coverage, retain the old watermark and the failure. Rerun the failed source using the same window and previously committed source snapshots, or supply coverage back to the missing watermark in a later window. Follow the actual source limits and Retry-After at acquisition time. This version processes the snapshots provided by a caller.
- Report new local imports, delayed imports, observed first sightings, journal publication, revisions and supported correction/retraction events with evidence. Old publication dates classify delayed imports only after the local comparison succeeds. An unverified sighting stays in the ledger. Status notices keep a separate notice identity and a target work. Default local digests queue verified local imports, comparable new state observations, version updates and supported status notices. Late imports are ledger-only by default. A verified withdrawal or retraction suppresses a concurrent discovery alert for that work. Retain unchanged rows, meaningful metadata changes and review reasons.
- One SQLite transaction binds source watermarks, window receipts, work history, and unique notification-event entries. A repeat of the same snapshot fingerprints returns the recorded decision and queues zero additional events. Recovering a source within an unfinished window rechecks earlier queued decisions in that window for new withdrawal or retraction evidence. If some source files change after their snapshot was committed, add a new window with documented overlap or backfill. A late correction to a sealed snapshot remains an explicit new observation. Coverage is bounded by the recorded source intervals.

## Minimal invocation

From the Skill directory, run the following on the fictional inputs in `examples/demo.json`. Use a fresh state path to start over.

```sh
python -B scripts/track.py add --manifest examples/demo.json --state demo.sqlite
python -B scripts/track.py replay --manifest examples/demo.json --state demo.sqlite --out demo-ledger.json
python -B scripts/track.py view --id demo-subscription --state demo.sqlite --out demo-view.json
python -B scripts/track.py pause --id demo-subscription --state demo.sqlite
python -B scripts/track.py resume --id demo-subscription --state demo.sqlite
```

Example output excerpt. The first window contains one queued `new_import` and one ledger-only `late_import`. The next complete window is empty.

```json
{
  "case_id": "fictional-demo",
  "windows": [
    {"id":"w1","status":"ok","newly_queued":1},
    {"id":"w2","status":"empty","newly_queued":0}
  ]
}
```

Inspect `windows[].sources`, `windows[].ledger`, `windows[].events` and `windows[].digest` for the actual row counts, locators, timestamps and queue decisions. Pause preserves state. Resume with an appropriate retained coverage interval. Keep the SQLite file and manifest on a writable local filesystem. The CLI records the local queue. A caller arranges delivery. My NCBI offers native alerts on a saved PubMed search. This local approach serves users who need to replay the exact cross-source decision and deduplicate version and status updates. [PubMed alert instructions](https://pubmed.ncbi.nlm.nih.gov/help/#create-an-email-alert-for-a-search)
