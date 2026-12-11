# Interface and field dictionary

Version 1.1.0. Assemble one case using Python 3.10 or later. The scripts run from any working directory. Use a copy of the Skill directory with `SKILL.md` at its root. In Harbor, use the mounted copy at `/skills/weekly-skill`. The commands below show a local layout.

```sh
python -B skill/scripts/case_run.py prepare --input input --work work --out output
python -B skill/scripts/case_run.py find --input input --work work --source paper.pdf "Methods" "Table 2" "uncertainty"
python -B skill/scripts/case_run.py finish --input input --work work --out output
python -B skill/scripts/case_run.py check --input input --work work --out output
```

`prepare` summarizes required fields and indexes declared local material, or scans the input tree for familiar formats when no local references are recognized. Compare the listed files with the actual case. Use `--sources` to override file discovery. Paths stay inside the input root, including for case-declared missing files. Embedded `paragraphs`, `source_paragraphs`, `passages` and `excerpts` in supported case fields receive independent field locators. `find` returns physical page and line windows or a JSON Pointer for each matching field. Use the raw document to interpret ambiguities.

Save `draft.json` in the work directory. `finish` writes the three artifacts, checks source hashes and rereads the final JSON. It returns a nonzero exit code when contract projection or output validation needs correction. `checkpoint` writes an intermediate result, with explicit contract errors if fields still need filling. `check` independently rebuilds and compares the existing artifacts. For direct use of the underlying tools or for a targeted OCR retry, use these commands.

```sh
python -B skill/scripts/source_index.py index --root input --out work/index.json paper.pdf supplement.tsv
python -B skill/scripts/source_index.py show --index work/index.json --source paper.pdf --find "Table 2"
python -B skill/scripts/source_index.py show --index work/index.json --source paper.pdf --page 4 --from-line 12 --to-line 30
python -B skill/scripts/nanopub.py build --case input/case.json --index work/index.json --draft work/draft.json --root input --out-dir output
python -B skill/scripts/nanopub.py check --case input/case.json --index work/index.json --draft work/draft.json --root input --out-dir output
```

Index the actual sources. Source paths use forward slashes relative to the input root, including spaces. For plain text, pass UTF-8 MD, TXT, TSV, CSV, JSON or JSONL. XML, HTML and TeX are indexed as raw lines. For PDF, use Poppler with `pdftotext` and `pdftoppm` on PATH, or the optional PyMuPDF alternative. `prepare --ocr --ocr-lang eng` or `index --ocr --ocr-lang eng` attempts OCR on pages without readable text. Use `index --ocr-page 4` when a page's existing text layer misses the relevant image content. This reindexes the chosen sources. Use `tesseract` with the specified language data or the optional Python package `tesserocr` and its corresponding `TESSDATA_PREFIX`. Retain the language and OCR method in review. Render a page for visual inspection when necessary, for example with `pdftoppm -f 4 -l 4 -r 220 -singlefile -png input/paper.pdf work/page4`. The scripts make no network requests.

## Draft

An Agent reads the material and writes this input. The compiler anchors, combines exact duplicate keys, flags disagreements, and emits the files. The Agent decides entailment and evidence sufficiency.

| Draft key | Contents |
| --- | --- |
| `status`, `status_reason` | `success`, `partial`, `undetermined`, `refused`, or `failed`. Give the relevant reason and handoff location for incomplete runs. |
| `assertions[]` | `statement`, `subject`, `relation`, `object`, `scope`, `polarity`, `knowledge`, `confidence_basis`, `evidence[]`. Optional `targets` lists task target labels. |
| `scope` | Object containing the actual qualifying conditions, such as population or specimen, method, comparator, temperature, time, denominator, or metric. Keep distinct scopes distinct. |
| `polarity` | `affirmed`, `negated`, or `inconclusive`. State the same proposition consistently in the statement and triple components. |
| `knowledge` | `observed` for study data, `reported` for source attribution, `inferred` with an explicit derivation, and `hypothesized` for an attributed conjecture. |
| `assessment` | Optional `evaluate`, `disputed`, or `insufficient`. Keep conflicting and insufficient candidates with their assessment when the case needs them. |
| `quantity` | Optional object with string `value`, `unit`, `uncertainty`, and, if useful, `metric`. For an observed measurement give the source notation. Derived values use `inferred` and cite the operands and calculation. |
| `confidence_basis` | Short assessment of directness, applicability, and limits. An anchor verifies the location of a quote, and never measures scientific confidence by itself. |
| `evidence[]` | Each item has the exact `source` path, a `role`, and either `quote` for text or `mode: "visual"` and `observation`. Use `page` for a PDF physical page. |
| `evidence[].cell` | For CSV, TSV or pipe Markdown, use `{"header_line":1,"row":{"Sample":"A"},"column":"Mass (mg)"}` in place of the quote. Add `row_line` when identical labels recur. Retains original header and row quotes. For PDF run `case_run.py table --source paper.pdf --page 4` first, then cite `{"page":4,"table":1,"row_index":2,"column_index":3}`, with optional exact row-label map. Row and column indices begin at 1. The result retains the extracted cell text and bounding box. Mark the measurement cell with `covers:["value","unit"]`. Cite separate uncertainty cells with `covers:["uncertainty"]` and independent unit text with `covers:["unit"]`. Conditions can use the recovered row context. |
| `evidence[].role` | `supports`, `qualifies`, `contradicts`, or `context`. A header, scale, or condition may qualify a supporting data fragment. |
| `evidence[].covers` | Optional list describing the evidence contribution. Values are `subject`, `relation`, `object`, `value`, `unit`, `scope`, `comparator`, `uncertainty` and `method`. The build report highlights quotes over 340 characters for review. Together the fragments should contain each material piece of evidence. |
| Location hints | Optional `line_start` and `line_end` narrow the search. Both are inclusive and 1-based. For embedded fields use `source:"case.json"` and `json_pointer` or `paragraph_id`. Line numbers there are relative to the decoded field. `section`, `label`, `row`, `column`, `panel`, and `detail` are descriptive. Visual evidence needs `page` and a label or precise region. |
| `sources` | Object keyed by indexed file path. For each source give `title`, `authors` as an array, `year` as an integer, `version`, `doi`, `identifiers` as an object, and `data_origin` when known. Use null or omit unknown fields. |
| `metadata_evidence[]` | Optional in each source record. Use the evidence item form and add `fields`, an array of the metadata keys it supports. `source` defaults to the containing file. Source title pages and accompanying records can be cited separately. |
| `requested_targets`, `coverage` | Declare the task's target IDs when the case lacks its own list. Coverage entries can include `{"target":"...","state":"not_reported","searched":["paper.pdf page 3 Methods"],"note":"..."}`. The compiler links answered targets to accepted assertions and retains missing or conflicting targets for review. Supported absence states are `not_reported`, `not_measured`, `not_tested` and `not_applicable`. They require a searched location and a readable source. |
| `uncertainties` | Suggested entries `{"target":"...","kind":"not_reported","reason":"...","next_review":"..."}`. Other useful kinds are `source_missing`, `insufficient_evidence`, `conflict`, `scan`, and `tool_error`. |
| `change_log` | Optional array of meaningful case decisions and corrections. The script adds exact deduplication and detected polarity conflicts. |
| `contract_values` | Optional object of case-specific field names and verified values, at the nesting the case requests. Fill from supported records and clearly express pending work. Keep `case_id` identical to the input. |
| `status_labels` | Optional mapping from computed states to equivalent contract strings. Example `{"success":"completed","partial":"partially_completed"}`. An unresolved run cannot reuse a completion label. |

Read the actual `output_contract`. The compiler handles required-field lists, field maps, and common JSON Schema forms such as objects, arrays, required fields, enums, nested item types, and local references. A strict schema projects declared fields at each level. To reuse verified fields in a different structure, use a JSON pointer into the ledger inside `contract_values`. For example, `{"findings":{"claims":{"$ledger":"#/assertions"},"conflicts":{"$ledger":"#/conflicts"}}}`. Use the computed state for literal or renamed status fields. The contract checker reports missing names and type conflicts. For advanced schema keywords or prose contracts, review the original contract independently and keep the validated ledger available. Build writes the recoverable result and reports issues. Check returns nonzero for schema or replay discrepancies. A case can pass the mechanical check while accurately retaining unresolved scientific issues.

## Result and replay

The compiler emits `result.json` for the case, `ledger.json` for further review, and `assertions.trig` for downstream graph tools. Read `review_queue` before using an assertion. Text anchors retain the quote, exact source path and ID, PDF page when applicable, start/end lines, and adjacent text. Matching uses Unicode NFC, common PDF ligature expansion, and whitespace folding. It preserves signs, exponent notation, casing and unit symbols. An ambiguous match lists candidate locations for narrowing the search. OCR and visual readings are labeled for review. An optional visual illustration with the `context` role can coexist with a supported claim and is marked `blocking: false`. The Agent checks whether the located evidence entails the claim.

Content IDs are local. A source ID uses SHA-256 of its original bytes, and the full digest stays in the ledger. An assertion ID hashes case ID, scoped subject, relation, object, polarity, epistemic mode and optional quantity. Matching these exact keys combines evidence while preserving differing qualifiers and contradictory readings. For an observed quantity, use the original numeric and unit notation in the evidence. Give `unit: null` when a unit is unreported, or use `"1"` for a clearly dimensionless quantity. The numeric audit compares the statement and scientific conditions with supporting or qualifying fragments, accepting equivalent decimal tokens and common small counts written in words. Page and section references serve as locators. A measured value must occur in its cited measurement cell when using structured evidence. Distinct decimal readings with identical scope, metric, and unit are flagged for comparison. The Agent checks scientific meaning, uncertainty, rounding and correction history. Confidence levels summarize the evidence checks with a separate reasoning field.

TriG follows the four-graph layout for supported and inferential records. Each graph record uses a locally minted URN and records the polarity and knowledge mode. The JSON ledger retains all metadata, pending evidence, and conflicts. The TriG records are local drafts for validation and reuse. Publishing to a Nanopublication network would require that network's identifier, signature and metadata workflow. The Skill is maintained as a versioned text bundle. When changing the vocabulary or identity fields, increment the interface version and replay the worked example and regression cases.

References for graph shape, provenance and quote anchoring. [Nanopublication guidelines](https://nanopub.net/docs/guidelines/) · [W3C PROV-O](https://www.w3.org/TR/prov-o/) · [W3C Web Annotation Data Model](https://www.w3.org/TR/annotation-model/#text-quote-selector)
