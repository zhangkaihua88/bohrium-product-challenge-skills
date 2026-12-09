# Screening interface

The helpers use Python 3.10 or newer with the standard library. Resolve the scripts against the actual skill base directory supplied by Harness. Set `SKILL_DIR` to that directory for the examples below. The contest normally mounts it at `/skills/weekly-skill`. All commands operate on local files. The judge receives the case-native outputs, so use intermediate files in a writable work directory.

## Prepare

```sh
python3 "$SKILL_DIR/scripts/screening.py" prepare \
  --case /input/case.json --records-pointer /candidates \
  --out /app/work/screening-worklist.json
```

Replace the pointer with the actual array and compare the worklist count and occurrences with the source. Nested arrays use JSON Pointer notation. Omit the pointer for a top-level candidate array in a separate `--records-file`, or when the case has a single conventional candidate array. A separate JSON file can represent CSV or multiple declared inputs after normalization. Preserve the original identifiers and source locators inside each normalized record. Use `--source-label` to record the original relative input path. Supply `--top-k` if the task declares it outside the parsed fields. For a case requesting the full eligible list without a k, pass the candidate count as `--top-k`. The default of 10 is for generic calls.

The worklist preserves each original record with a local key such as `r0001`. Refer to the local keys in assessments even when IDs repeat. The local key is not a bibliographic identifier. Use original case and candidate IDs in the final output.

## Supply the case assessments

Create one JSON object with a `criteria` array and an `assessments` array. For each criterion use an `id`, a `role` (`required` or `priority`), and a `description`. A criterion's `scope` defaults to `work`. Use `version` for a truly version-specific condition in the task. A priority `weight` is an optional positive integer with default 1. A confirmed match adds its weight. Use `"include_indirect": true` only when the case includes indirect studies in the shortlist.

For each assessment supply the fields below.

| Field | Content |
| --- | --- |
| `key` | Exact worklist key |
| `relevance` | `direct`, `indirect`, `irrelevant`, or `undetermined` |
| `reason` | What drove the judgment and what would change it if unsettled |
| `checks` | Object keyed by all criterion IDs. Each check gives a `state` of `match`, `mismatch`, or `unclear`. Asserted matches and mismatches include an `evidence` array. An unclear check includes a `note`. |
| `relevance_evidence` | Optional direct evidence of relevance or irrelevance, using the same anchor format |
| `uncertainties` | Optional list of what is missing, any label disagreement, or the next verification action |

An anchor `{"pointer":"/abstract","quote":"verbatim fragment"}` is checked against the field of the current record. If evidence is supplied in local UTF-8 text, use `{"file":"notes/a.txt","start_line":7,"end_line":9,"quote":"fragment"}` and set `--source-root` to its directory tree. A unique relative `source_file` or a member of `source_files` in the original record binds a dedicated document to that candidate. For a shared transcript or extracted text, define `source_bindings` in the assessments using original source locations, for example `{"r0003":[{"file":"notes/a.txt","start_line":5,"end_line":14,"source_locator":"input/paper-a.pdf p.2 Methods"}]}`. Use `derived_from`, relative to the source root, when a declared raw file was transformed into a readable excerpt. For concatenated excerpts, give nonoverlapping line ranges for different originals. Extract PDF text into a writable work area and keep the original PDF/page locator. An evidence line range must be within that candidate's bound excerpt. A multi-record relationship anchor must name its `record_key` even when it uses a file. Quotes may differ only in whitespace. The check verifies the quotation's presence. The assessment must still explain its meaning.

Optionally add `relations` with two `members` (worklist keys), a `kind` of `duplicate`, `version`, `related`, `distinct`, or `possible`, and a `reason`. Merges require `evidence` identifying the relationship. For a record-field anchor include `record_key` for one of the two members. Use `related` for separate reports in a study family and `distinct` for independently corroborated different works, such as identical titles with different cohorts. Supply evidence for `distinct`. A distinct-report relation blocks merges across either direct or chained links. Explicitly evidenced duplicate and version relations take precedence over inferred DOI merges. Identify any real conflict before deriving the final rank. Material problems accessing the inputs can be recorded in `source_issues` with the affected scope and reason.

For a label conflict, optionally set `adjudication` on the assessment. Use `prior_label_pointers` pointing to the actual original opinion fields, `criterion_ids`, `status` of `resolved` or `unresolved`, `reason`, and `evidence` tied to that candidate. Resolved adjudications need evidence. The helper copies the located opinions and the final row decision into the ledger.

When a query was actually applied, optionally add a `query_runs` array at the top level. Each run contains `id`, exact `input`, `source`, `hits` as local keys, and `omissions` as `{"key":...,"reason":...}` objects. If it covers a subset, name its `scope_keys`. Hits and omissions must account for that scope once each. This ledger records a query performed on the supplied or authorized source. Use the question and evidence to screen every input row even when absent from query hits.

## Rank and check

```sh
python3 "$SKILL_DIR/scripts/screening.py" rank \
  --inventory /app/work/screening-worklist.json \
  --assessments /app/work/screening-assessments.json \
  --source-root /input --out /app/work/assembled-screening.json
```

An evidence-backed required mismatch excludes. An unresolved required condition sends the row to review unless affirmative evidence independently supports exclusion. Direct, eligible records can be kept, as can indirect ones if opted in. After grouping, incompatible study evidence or keep/exclude judgments on the same version are marked for review. An exclusion supported only by version-scoped criteria on a separately verified version does not disqualify an eligible version. For equally relevant eligible representatives, confirmed priority evidence takes precedence and publication stage breaks a remaining tie unless the case says otherwise. Ledger decisions and group decisions remain distinct.

The helper returns a group ranking, selected keys, counts, row-level judgments, alias links, and an eligibility review queue. Unresolved identity links appear separately in `identity_review_keys`. It uses an exact-k stable cut by default. If the case gives an explicit secondary rule such as publication date ascending then source ID, derive that order from the actual metadata and set `tie_break_order` with every worklist key once and a `tie_break_basis` describing the rule. This order breaks ties after decision, relevance and confirmed priority. It also breaks ties between equally qualified representatives with the same stage preference. Use `--include-ties` only if the task wants all records with the same relevance and confirmed priority at the cutoff. With `--allow-partial`, unassessed rows stay visible and the run is labelled partial. A validation failure leaves an existing output intact.

An explicit [quantitative rank rule](metric-order.md) can override the default priority order of eligible groups. Write the case-native result from the verified ledger. Resolve `selected_keys` to their original `record_id` values for an ID shortlist. Iterate the entire ledger for the per-occurrence output and retain alias mappings. Attach the case query, coverage counts and original source locators when requested. Translate any other case-specific eligibility or ordering rule explicitly and record that transformation. The following command assumes the native fields are `records` and `shortlist`.

```sh
python3 "$SKILL_DIR/scripts/check_contract.py" \
  --case /input/case.json --result /app/output/result.json \
  --inventory /app/work/screening-worklist.json --records-pointer /records \
  --ranking /app/work/assembled-screening.json --shortlist-pointer /shortlist
```

Use the actual native pointers. Set `--record-id-pointer` and `--shortlist-id-pointer` for ID fields inside objects. Use `--inventory-id-field` and `--shortlist-id-field` with `location` or `key` when the case addresses occurrences that way. Use the `--ranking` comparison when the native shortlist follows the helper's selected keys. Give `--artifact relative/path` once for every required file. Use `--case-id-pointer` for a declared alternate case identifier. Use `--case-id-in-input-only` only when the original case explicitly uses a closed result schema that forbids an output case identifier. Keep `case_id` by default. A `manual_review` status lists unsupported or unrecognized schema constraints. Check those constraints, any case-specific order, attachment content and source interpretation directly.
