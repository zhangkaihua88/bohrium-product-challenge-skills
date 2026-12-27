"""Narrow, replayable comparisons. Never use surrounding prose as numeric operands."""
from collections import defaultdict
from decimal import Decimal
import re

from source_index import stable_id

ORDER = {"higher_than": 1, "lower_than": -1}
DECIMAL = re.compile(r"[+−-]?(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][-+]?\d+)?")
TERM = re.compile(r"(?P<neg>\bnot\s+|不|未)?(?:(?P<up>高于|大于|多于|\b(?:higher|greater|larger|more)\s+than\b)|"
                  r"低于|小于|少于|\b(?:lower|less|smaller|fewer)\s+than\b)",re.I)
NOTICE = re.compile(r"勘误|更正|改为|应为|订正|修正|撤回|写反|误印|\b(?:corrigendum|errat(?:a|um)|"
                    r"correct(?:ion|ed|s)|replac(?:es|ed)|supersedes|should read|reversed)\b",re.I)


def literal_label(label, text):
    return re.search(r"(?<![A-Za-z0-9])" + re.escape(label) + r"(?![A-Za-z0-9])", text) is not None


def readings(text, s, o):
    """Only unambiguous binary comparisons with both names printed in one clause."""
    for clause in re.split(r"[。;；!?！？]|\.\s+", text):
        terms = list(TERM.finditer(clause))
        if len(terms) != 1:
            continue
        match = terms[0]
        left, right = clause[:match.start()], clause[match.end():]
        normal = literal_label(s,left) and literal_label(o,right)
        reverse = literal_label(o,left) and literal_label(s,right)
        if normal != reverse and not (literal_label(o if normal else s,left) or literal_label(s if normal else o,right)):
            yield ((1 if match["up"] else -1) * (1 if normal else -1), bool(match["neg"]))


def binary_order(claim):
    direction = ORDER[claim["relation"]]
    sign = claim["polarity"] == "negated"
    if claim["polarity"] == "inconclusive":
        return
    if len(TERM.findall(claim["statement"]))>1:
        return "compound_comparison", "Separate each comparison. Keep the operand and limiting context with each result."
    roles = {"subject":[], "comparator":[]}
    observed = set()
    for e in claim["evidence"]:
        if e["verification"] != "anchored":
            continue
        if "cell" in e and e["role"] in {"supports", "qualifies"}:
            for name in roles:
                if name in e.get("covers", ()):
                    roles[name].append(e)
        elif e["role"] == "supports":
            observed.update(readings(e["quote"], claim["subject"], claim["object"]))
            # Protect explicitly labelled experimental strata. Other wordings need manual review.
            def label(text):
                m = re.match(r"^([^。；:：,，]{1,30}?)(?:[:：]|下，)", text)
                return m[1] if m else None
            expected, found = label(claim["statement"]), label(e["quote"])
            if expected and found and expected in claim["scope"].values() and expected!=found:
                if list(readings(e["quote"], claim["subject"], claim["object"])):
                    return "condition_mismatch", "Check the printed stratum on the result against the statement."
    stated = set(readings(claim["statement"],claim["subject"],claim["object"]))
    if len(stated)==1 and (direction,sign) not in stated:
        return "statement_direction", "Check the statement against its subject, predicate, comparator and polarity."
    if len(observed)==1 and (direction,sign) not in observed:
        return "source_direction", "The cited comparison has a different order or negation. Check the two names."
    if not all(len(items)==1 for items in roles.values()):
        return
    a,b = roles["subject"][0],roles["comparator"][0]
    x,y = a["cell"],b["cell"]
    keys=("page","table","header_line","column","column_index")
    if a["source"]!=b["source"] or any(x.get(k)!=y.get(k) for k in keys):
        return "incomparable_cells", "Verify units and definitions across columns before inferring an order."
    if not all(DECIMAL.fullmatch(c["value"]) for c in (x,y)):
        return
    left,right=(Decimal(c["value"].replace("−","-")) for c in (x,y))
    actual=(left>right)-(left<right)
    claim["comparison"]={"column":x["column"], "subject_value":x["value"],"comparator_value":y["value"],
                         "subject_evidence_id":a["id"],"comparator_evidence_id":b["id"],
                         "numeric_order":{1:">",0:"=",-1:"<"}[actual]}
    if (actual==direction)==sign:
        return "cell_direction", f"Printed order is {left} {claim['comparison']['numeric_order']} {right}."


def check_orders(case_id, claims, queue):
    groups=defaultdict(list)
    for c in claims:
        if c["relation"] not in ORDER or c["support_status"] not in {"supported","inferred"}:
            continue
        problem=binary_order(c)
        if problem:
            c.update(support_status="needs_review",confidence="low")
            queue.append({"code":problem[0],"assertion_id":c["id"],"reason":problem[1]})
            continue
        # Opposing directions are comparable only for the same identified metric and scope.
        metric=(c.get("metric") or c["scope"].get("metric") or c["scope"].get("指标")
                or (c.get("quantity") or {}).get("metric"))
        if not metric or c["polarity"]!="affirmed" or c["knowledge"]=="hypothesized":
            continue
        pair=sorted([c["subject"],c["object"]])
        key=stable_id("c",[case_id,pair,metric,c["scope"]])
        groups[key].append((ORDER[c["relation"]] * (1 if c["subject"]==pair[0] else -1), c))
    conflicts=[]
    for key,group in groups.items():
        if len({direction for direction,_ in group})<2:
            continue
        conflicts.append({"id":key,"kind":"opposite_directions","assertion_ids":[c["id"] for _,c in group]})
        for _,c in group:
            c.update(support_status="disputed",confidence="low")
            queue.append({"code":"opposite_directions","assertion_id":c["id"],"conflict_id":key,
                          "reason":"Check scope, direction and version. Retain both readings until resolved."})
    return conflicts


def correction(index, raw, claim, anchor):
    """Retain history outside current evidence. Do not choose a version by its date."""
    if not isinstance(raw,dict):
        raise ValueError("correction needs previous and notice evidence")
    previous,notice=(anchor(index,raw.get(k)) for k in ("previous","notice"))
    current=[e for e in claim["evidence"] if e["role"]=="supports" and e["verification"]=="anchored"]
    if not current or any(e["verification"]!="anchored" for e in (previous,notice)):
        raise ValueError("Locate the original, explicit correction notice and replacement.")
    if not NOTICE.search(notice["quote"]) or notice["id"]==previous["id"]:
        raise ValueError("Check the correction wording and location. A later date alone is insufficient.")
    if any(e["id"]==previous["id"] for e in current):
        raise ValueError("Keep the superseded passage separate from current support.")
    previous["role"],notice["role"]="superseded","correction_notice"
    return {"action":"corrected","assertion_id":claim["id"],"previous":previous,"notice":notice,
            "current_evidence_ids":[e["id"] for e in current]}


def import_changes(entries, claims, index, anchor, queue):
    """Replay explicit before/after logs. Never trust an ID copied from an earlier build."""
    log=[]
    for i,entry in enumerate(entries,1):
        if isinstance(entry,dict) and all(isinstance(entry.get(k),dict) for k in ("before","after","correction_basis")):
            try:
                after=anchor(index,entry["after"])
                found=[c for c in claims if any(e["id"]==after["id"] and e["role"]=="supports"
                       and e["verification"]=="anchored" for e in c["evidence"])]
                if len(found)!=1:
                    raise ValueError("The replacement must match a unique current support passage.")
                c=found[0]
                validated=correction(index,{"previous":entry["before"],"notice":entry["correction_basis"]},c,anchor)
                if c.setdefault("correction",validated)!=validated:
                    raise ValueError("Check the conflicting correction entries.")
                entry={**entry,"current_assertion_id":c["id"]}
            except (ValueError,TypeError) as error:
                queue.append({"code":"correction_log_review","position":i,"reason":str(error)})
        log.append(entry)
    return log
