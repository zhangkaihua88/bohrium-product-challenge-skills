"""Check declared assessment coverage and optionally replay individual quantitative facts."""

import copy
import re
from decimal import Decimal

from contract import pointer_value
from retained import identity

NUMBERS = re.compile(r"(?<![\w.])[+-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?:[eE][+-]?\d+)?(?!\d|\.\d)")
FACT_ROLES = {"full_text", "supplement", "abstract"}


def words(value):
    return " ".join(value.casefold().split()) if isinstance(value, str) else ""


def target_coverage(case, plan, papers):
    """Match explicit targets only. A reviewer can transcribe additional targets from task.md."""
    required = []
    for records in (case.get("required_assessments"), case.get("required_papers"), plan):
        if not isinstance(records, list):
            continue
        for record in records:
            if isinstance(record, str):
                record = {"paper_id": record}
            if not isinstance(record, dict):
                continue
            paper_id = identity(record.get("paper_id") or record.get("doi") or record.get("id"))
            if not paper_id:
                continue
            target_key = record.get("target_id")
            target = record.get("target")
            row = {"paper_id": paper_id}
            if isinstance(target_key, str) and target_key.strip():
                row["target_id"] = target_key.strip()
            elif isinstance(target, str) and target.strip():
                row["target"] = target.strip()
            if row not in required:
                required.append(row)
    missing = [
        row for row in required if not any(
            identity(paper["paper_id"]) == row["paper_id"]
            and (not row.get("target_id") or paper.get("target_id") == row["target_id"])
            and (not row.get("target") or words(paper["target"]) == words(row["target"]))
            for paper in papers
        )
    ]
    return {"expected": required, "missing": missing}


def numeric_sequence(text):
    text = re.sub(r"(?<=\d)[\u202f\u2009\u00a0](?=\d{3}(?!\d))", "", text.replace("−", "-"))
    return [Decimal(match.group().replace(",", "")) for match in NUMBERS.finditer(text)]


def numeric_tokens(text):
    return set(numeric_sequence(text))


def numerical_values(value):
    if type(value) in (int, float):
        return {Decimal(str(value))}
    if isinstance(value, list) and value and all(type(item) in (int, float) for item in value):
        return {Decimal(str(item)) for item in value}
    return set()


def matches_fact(value, evidence):
    observed = []
    for item in evidence:
        if item["verification"] == "matched" and item["role"] in FACT_ROLES and item["stance"] == "supports":
            observed.extend(numeric_sequence(item["quote"]))
    if isinstance(value, list) and numerical_values(value):
        sequence = iter(observed)
        return all(any(actual == Decimal(str(number)) for actual in sequence) for number in value)
    expected = numerical_values(value)
    return bool(expected) and expected <= set(observed)


def review_facts(facts, checks, paths, index):
    """A numerical check detects unsupported literals. Statistical interpretation is reviewed separately."""
    facts = copy.deepcopy(facts)
    results = []
    warnings = []
    if not isinstance(checks, list):
        return facts, results, warnings
    for spec in checks:
        if not isinstance(spec, dict):
            continue
        field = spec.get("field")
        try:
            value = pointer_value(facts, field)
        except (KeyError, ValueError):
            warnings.append(f"Unknown result_fact pointer {field!r}.")
            continue
        if value is None:
            continue
        evidence = [
            index.anchor(item) if isinstance(item.get("path"), str) and item["path"] in paths
            else {**item, "verification": "source_not_bound_to_paper"}
            for item in (spec.get("evidence") if isinstance(spec.get("evidence"), list) else [])
            if isinstance(item, dict)
        ]
        if matches_fact(value, evidence):
            results.append({"field": field, "verification": "numerical_literals_replayed", "evidence": evidence})
            continue
        if numerical_values(value):
            if not field:
                facts = None
            else:
                base, _, tail = field.rpartition("/")
                holder = pointer_value(facts, base)
                key = int(tail) if isinstance(holder, list) else tail.replace("~1", "/").replace("~0", "~")
                holder[key] = None
            results.append({"field": field, "verification": "unresolved", "reported_value": value, "evidence": evidence})
            warnings.append(f"Numerical fact {field!r} was withheld because its bound anchors did not replay the value.")
        else:
            warnings.append(f"Numerical check does not apply to non-numeric result_fact {field!r}.")
    return facts, results, warnings
