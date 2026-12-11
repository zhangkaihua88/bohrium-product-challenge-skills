# Retained evidence and subscription replay

Version 1.1.0. Requires Python 3.10+ and SQLite from the Python standard library. Optional `jsonschema` checks the declared schema. The standard-library fallback checks basic nested constraints and reports partial validation. The interface takes a UTF-8 JSON manifest with JSON, JSONL, CSV or TSV for retained rows. Use offsets or UTC for portable examples. An IANA zone requires the system time-zone database or Python `tzdata`. In Harbor use the supplied tools for the original PDF or publisher pages when needed.

## Manifest

The runtime manifest is the replay mapping. Preserve its input paths, fixed configuration, field mappings, query criteria, source outcomes and manual decisions with evidence. A source path is relative to `--evidence-root`, which defaults to the manifest's directory. File-backed snapshots store a SHA-256 of the raw file. Inline records stay in the manifest. The `manifest#/` prefix identifies a JSON Pointer within the retained replay manifest. Other file locators use JSON Pointers or CSV/TSV line numbers. For PDF and HTML-derived evidence set `locator` and per-field `field_evidence` to actual page, field, or section positions. Make the mapping version explicit with `mapping_version`.

| Object | Fields and meaning |
| --- | --- |
| Manifest | `case_id`, `subscription`, optional `baseline`, and `windows`. For query replay add `catalogs`, `queries` and optional `edges`. |
| `subscription` | `id`, `topic`, `sources` are required. Add `timezone` (default UTC), `lookback_hours` (default zero), `criteria`, query scope and `schedule` (documentary), and optional `alert_types`, `max_alert_groups` and `cancel_pending_on_status`. Reuse the same ID for the same configuration. |
| `baseline` | `as_of`, `complete_sources`, `snapshots`, and an evidence `locator`. Include prior positive rows even when complete coverage is unavailable. Declare coverage only for a comparable prior source scope. An explicit empty baseline has zero rows and retained coverage evidence. |
| Window | `id`, `start`, `end`, `snapshots`, and optional `queries` with supplied query provenance. Use sequential, non-overlapping scheduled windows. Status records successful, incomplete, and unresolved cases. |
| Snapshot | `source`, `status` (`ok`, `complete`, `empty`, or an explicit issue), `mode` (`delta` or `state`), `records` and/or `files`. Add `locator`, `query` or `query_ids`, `captured_at`, `pages`, `reason`, `retry_after`, `coverage_start` and `coverage_end`. Omitted coverage bounds use the nominal window. For full prior/current membership of an organizer-local import register use `state_basis: local_import_state`. For a failed or truncated fetch record the actual outcome and leave the source incomplete. |
| File reference | A path string or `{"path":"raw.json","pointer":"/payload/items","field_map":{"imported_at":"/local/imported_at"}}`. Common Crossref and Europe PMC JSON shapes are recognized. Explicit JSON pointer paths address custom lists or single rows. Field maps use original names or relative JSON Pointers. |
| Row | Bibliographic `source_id`, `doi`, `pmid`, `pmcid`, `arxiv_id`, `title`, `authors`, `venue`, `kind`, `version`, `publication_date`. Map `imported_at` and `modified_at` only from the relevant documented local evidence. Use `import_basis`, `observed_at`, `locator`, `url`, `selection` (`include`, `exclude`, `review`), `selection_reason`, `access`, `quality_flags`, `field_evidence` as applicable. Represent an explicit edge as `{"type":"has-preprint","target":"10.…","id_type":"doi","locator":"crossref.json#/message/relation/has-preprint/0"}`. |
| Catalog and queries | A catalog uses a source, capture status and row/file references. Each query describes `id`, exact `query` text when supplied, `reason`, `sources`, and optional `compare_to`. For lexical replay add `fields`, `must` (each phrase or OR group matches), `any` and `exclude`. For a captured response use `mode: retained`, explicit `returned_ids` and its `locator`. For graph replay add `seed_ids`, `direction` (`references`, `citing`, `both`) and optional `max_hops` (1 by default). Use directed `edges` or `edge_files` with `from`, `to`, and actual source locations. |

Retain the true snapshot schema and source scope when mapping. Crossref publication, deposit, and indexing dates carry different meanings. Europe PMC's index and publication dates stay in their own fields. Direct import timestamps in the replay schema describe the local feed being compared. Make the clock authority explicit. A date-only import is a civil-day interval. The engine holds it for review if only part of that day is inside the relevant window. A state comparison can bound an observation without assigning an exact timestamp. [Crossref date filters](https://www.crossref.org/documentation/retrieve-metadata/rest-api/rest-api-filters/) · [Europe PMC search syntax](https://europepmc.org/searchsyntax)

The query ledger records selected, excluded and review rows. Lexical phrases match within a field with its locator. An explicitly retained response uses its recorded identifiers and reports hits with unavailable metadata. A valid `compare_to` gives the added, removed and retained identifier sets under the same available scope. Reference paths use located edges, preserve direction at every hop, and use unambiguous observed identifier aliases. Candidate metadata retains conflicting values and their individual sources. Read original domain evidence for context-based relevance, study quality, and disputed metadata.

## Identity and notification rules

- Normalize DOI, PMID, PMCID, arXiv base identifiers and source-local identifiers. Strong identity assertions and explicitly directed version relations form a work group. Edition records preserve their own DOI, type, date and version. Conflicting identity claims or weak title-and-lead-author candidates go to review. Record identifiers, identity evidence, dates and missing fields for each row. [Crossref relations](https://www.crossref.org/documentation/schema-library/markup-guide-metadata-segments/relationships/) · [arXiv identifier and version guidance](https://info.arxiv.org/help/arxiv_identifier.html)
- Compare against the retained baseline and work history. Use half-open UTC windows with original times retained. Complete source snapshots advance their own watermark. Explicit failures, truncation, or a parsing issue retain that watermark, and good rows from the same capture remain visible for review. A lookback can only claim captured coverage. Supply `coverage_start` for a retained overlap. Rerun failed sources using the same window or give a subsequent snapshot that covers the gap. Follow the source limits and Retry-After at acquisition time.
- Report new local imports, delayed imports, observed first sightings, journal publication, revisions and supported correction/retraction events with evidence. Old publication dates classify delayed imports only after the local comparison succeeds. An unverified sighting stays in the ledger. Status notices keep a separate notice identity and a target work. Default local digests queue verified local imports, comparable new state observations, version updates and supported status notices. Late imports are ledger-only by default. A verified withdrawal or retraction suppresses a concurrent discovery alert for that work. Retain unchanged rows, meaningful metadata changes and review reasons.
- One transaction records watermarks, receipts, work history, and local queue entries. Replaying identical snapshots queues zero additional events. An earlier superseded snapshot becomes an explicitly marked archival replay, and the case runner requires the committed revision. `max_alert_groups` caps work groups by status, then version and discovery priority. Excess groups remain in `undelivered` with evidence. Mapping version 2 cancels earlier pending discoveries on supported withdrawal or retraction and holds disputed targets for review. It records the reason and original window. Same-window suppression also applies to version 1 manifests. The queue records local pending items. A caller handles delivery.

## Case output bindings

`case --case CASE.json --work WORK --out OUTPUT` accepts an explicit `--manifest` first. It also accepts a `manifest` or `replay_manifest` object/path, direct `subscription` and `windows` fields or `catalogs`/ `queries`, or a single declared `manifest.json` or `replay-manifest.json` in `material_paths`. The mapping must use the fields above. For an unfamiliar source layout, `inspect --root INPUT --out WORK/inventory.json` records files, byte sizes, hashes, and shallow JSON shapes. Open the relevant raw file and write a mapping with the actual row pointer and field names. Pass it using `--manifest MAPPING.json --evidence-root INPUT`.

`case` invokes `replay` with `WORK/subscriptions.sqlite` when the mapping includes tracking and also runs discovery when requested. It writes source ledgers, `case-facts.json`, `evidence-check.json`, and the output contract's common fields in `result.json`. The evidence check resolves source paths and JSON Pointers and verifies retained file checksums. Review actual text or PDF content for claims grounded in pages and sections. The standalone commands below use the same SQLite state directly. Use the case workflow when the supplied task defines a result contract.

`case-facts.json` exposes `/result`, `/windows_by_id/{id}`, and `/queries_by_id/{id}`. It records all event rows, earlier edition evidence, and source/queue outcomes. Use `project --case CASE.json --facts OUTPUT/case-facts.json --bindings BINDINGS.json --out OUTPUT` when the result contract uses custom names. Bind a field from a fact using `{"$from":"/some/path"}`. To map each row of an array, use `$each` and `as`. Pointers starting with `./` start inside the current row and `.` selects the complete row. Ordinary JSON values are used as supplied, so verify the provenance of any manually added claim.

```json
{
  "review": {
    "queue_total": {"$from": "/result/queued_count"},
    "changes": {
      "$each": "/windows_by_id/w1/events",
      "as": {
        "item": {"$from": "./identifier"},
        "change": {"$from": "./type"},
        "locations": {"$from": "./evidence"}
      }
    }
  }
}
```

Use the field names from the actual contract. Direct fields such as `windows`, `status` and `discovery` are only included when declared. A missing pointer is reported. `check --facts FACTS.json --bindings BINDINGS.json` additionally verifies that projected fields still agree with their saved facts. Manual semantic decisions require source review even when the JSON Schema accepts them.

## Minimal invocation

From the Skill directory, run the following on the fictional inputs in `examples/demo.json`. Use a fresh state path to start over.

```sh
python -B scripts/track.py case --case examples/case.json --work demo-work --out demo-output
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
