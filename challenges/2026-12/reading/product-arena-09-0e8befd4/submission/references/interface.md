# Interface and field dictionary

Version 1.0.0. Assemble one case using Python 3.10 or later. The scripts run from any working directory. Use a copy of the Skill directory with `SKILL.md` at its root. In Harbor, use the mounted copy at `/skills/weekly-skill`. The commands below show a local layout. Change the paths to the mounted paths for a Harbor run.

```sh
python -B skill/scripts/source_index.py index --root input --out work/index.json paper.pdf supplement.tsv
python -B skill/scripts/source_index.py show --index work/index.json --source paper.pdf --find "Table 2"
python -B skill/scripts/source_index.py show --index work/index.json --source paper.pdf --page 4 --from-line 12 --to-line 30
python -B skill/scripts/nanopub.py build --case input/case.json --index work/index.json --draft work/draft.json --root input --out-dir output
python -B skill/scripts/nanopub.py check --case input/case.json --index work/index.json --draft work/draft.json --root input --out-dir output
```

Index only the actual source files. Source paths use forward slashes relative to the input root, including spaces. For plain text, pass UTF-8 MD, TXT, TSV, CSV, JSON or JSONL. XML, HTML and TeX are indexed as raw text lines. For PDF, use a system Poppler installation with `pdftotext` and `pdftoppm` on PATH. The optional Python alternative for extraction is PyMuPDF. `index --ocr --ocr-lang eng` attempts OCR on pages without readable text when Poppler and Tesseract with the specified language data are installed. With mixed text and imagery, render the relevant page separately and inspect it. For example, `pdftoppm -f 4 -l 4 -r 220 -singlefile -png input/paper.pdf work/page4`. The scripts make no network requests and use original-source hashes when `--root` is set.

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
| `evidence[].role` | `supports`, `qualifies`, `contradicts`, or `context`. A header, scale, or condition may qualify a supporting data fragment. |
| Location hints | Optional `line_start` and `line_end` narrow the search. Both are inclusive and 1-based. `section`, `label`, `row`, `column`, `panel`, and `detail` are descriptive. Visual evidence needs `page` and at least `label` or precise `detail`. |
| `sources` | Object keyed by indexed file path. For each source give `title`, `authors` as an array, `year` as an integer, `version`, `doi`, `identifiers` as an object, and `data_origin` when known. Use null or omit unknown fields. |
| `metadata_evidence[]` | Optional in each source record. Use the evidence item form and add `fields`, an array of the metadata keys it supports. `source` defaults to the containing file. Source title pages and accompanying records can be cited separately. |
| `coverage` | Suggested entries `{"target":"...","state":"answered","note":"..."}`. Use the case's requirements and mention searched locations for unresolved targets. |
| `uncertainties` | Suggested entries `{"target":"...","kind":"not_reported","reason":"...","next_review":"..."}`. Other useful kinds are `source_missing`, `insufficient_evidence`, `conflict`, `scan`, and `tool_error`. |
| `change_log` | Optional array of meaningful case decisions and corrections. The script adds exact deduplication and detected polarity conflicts. |
| `contract_values` | Optional object of case-specific field names and verified values, at the nesting the case requests. Fill from supported records and clearly express pending work. Keep `case_id` identical to the input. |
| `status_labels` | Optional mapping from the computed ledger state to equivalent strings permitted by the case. Example `{"success":"completed","partial":"partially_completed"}`. |

Read the actual `output_contract`. The compiler handles required-field lists, field maps, and common JSON Schema forms such as objects, arrays, required fields, enums, nested item types, and local references. A strict schema projects declared fields at each level. To reuse verified fields in a different structure, use a JSON pointer into the ledger inside `contract_values`. For example, `{"findings":{"claims":{"$ledger":"#/assertions"},"conflicts":{"$ledger":"#/conflicts"}}}`. Use the computed state for literal or renamed status fields. The contract checker reports missing names and type conflicts. For advanced schema keywords or prose contracts, review the original contract independently and keep the validated ledger available. Build writes the recoverable result and reports issues. Check returns nonzero for schema or replay discrepancies. A case can pass the mechanical check while accurately retaining unresolved scientific issues.

## Result and replay

The compiler emits `result.json` for the case, `ledger.json` for further review, and `assertions.trig` for downstream graph tools. Read `review_queue` before using an assertion. Text anchors retain the quote, exact source path and ID, PDF page when applicable, start/end lines, and adjacent text. Matching uses Unicode NFC, common PDF ligature expansion, and whitespace folding. It preserves signs, exponent notation, casing and unit symbols. An ambiguous match lists candidate locations for narrowing the search. OCR and visual readings are labeled for review. Machine verification does not establish that a located sentence entails a claim.

Content IDs are local. A source ID uses SHA-256 of its original bytes, and the full digest stays in the ledger. An assertion ID hashes case ID, scoped subject, relation, object, polarity, epistemic mode and optional quantity. Matching these exact keys combines evidence while preserving differing qualifiers and contradictory readings. For an observed quantity, use the original numeric and unit notation in the evidence. Give `unit: null` when a unit is unreported, or use `"1"` for a clearly dimensionless quantity. The numeric audit compares the statement and scope with the supporting or qualifying fragments, accepting equivalent decimal tokens and common small counts written in words. It flags discrepancies for review. Distinct decimal readings with identical scope, metric, and unit are also flagged for comparison. The Agent checks entailment, uncertainty, rounding and correction history. Confidence levels summarize the evidence checks with a separate reasoning field.

TriG follows the four-graph layout for supported and inferential records. Each graph record uses a locally minted URN and records the polarity and knowledge mode. The JSON ledger retains all metadata, pending evidence, and conflicts. The TriG records are local drafts for validation and reuse. Publishing to a Nanopublication network would require that network's identifier, signature and metadata workflow. The Skill is maintained as a versioned text bundle. When changing the vocabulary or identity fields, increment the interface version and replay the worked example and regression cases.

References for graph shape, provenance and quote anchoring. [Nanopublication guidelines](https://nanopub.net/docs/guidelines/) · [W3C PROV-O](https://www.w3.org/TR/prov-o/) · [W3C Web Annotation Data Model](https://www.w3.org/TR/annotation-model/#text-quote-selector)
