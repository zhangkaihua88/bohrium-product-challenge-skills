"""Replay scalar arithmetic, with exact fractions and explicit source and unit checks."""
import ast
import math
import operator
import re
from dataclasses import dataclass
from decimal import Decimal, localcontext
from fractions import Fraction

from evidence import quote_matches, quote_spans
from mathml import GROUPS, apply_inherited_variants, render, upright_run

NUMBER = re.compile(r"[+\-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+\-]?\d{1,2})?")
OBSERVED_NUMBER = re.compile(r"(?<![\w.^+\-−])[+\-−]?(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][+\-]?\d{1,2})?(?!\d|\.\d|[eE][+\-−]?\d)")
SUPERSCRIPTS = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹⁻⁺", "0123456789-+")
STRUCTURAL_OPERATORS = {"+": "+", "-": "-", "−": "-", "·": "*", "⋅": "*", "×": "*",
                        "⁢": "*", "*": "*", "/": "/", "÷": "/", "(": "(", ")": ")"}
PRECEDENCE = {"+": 1, "-": 1, "*": 2, "/": 2}
OPS = {ast.Add: "+", ast.Sub: "-", ast.Mult: "*", ast.Div: "/", ast.Pow: "^", ast.UAdd: "+", ast.USub: "-"}


class CheckError(ValueError):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def need(status, message):
    raise CheckError(status, message)


def fraction(value):
    text = str(value).replace("−", "-")
    if len(text) > 45 or not NUMBER.fullmatch(text):
        need("needs_review", f"invalid or unsupported numeric literal {text!r}")
    return Fraction(text)


def merge_dims(left, right, sign):
    dims = dict(left)
    for key, exponent in right:
        dims[key] = dims.get(key, 0) + sign * exponent
    return tuple(sorted((key, value) for key, value in dims.items() if value))


@dataclass(frozen=True)
class Qty:
    value: Fraction
    dims: tuple = ()

    def apply(self, op, other):
        if op in {"+", "-"}:
            if self.dims != other.dims:
                need("unit_mismatch", f"{op} requires equal dimensions")
            return Qty((operator.add if op == "+" else operator.sub)(self.value, other.value), self.dims)
        if op == "*":
            return Qty(self.value * other.value, merge_dims(self.dims, other.dims, 1))
        if op == "/":
            if not other.value:
                need("undefined", "zero denominator")
            return Qty(self.value / other.value, merge_dims(self.dims, other.dims, -1))
        if op != "^":
            need("needs_review", f"unsupported operation {op}")
        if other.dims or other.value.denominator != 1 or abs(other.value) > 12:
            need("needs_review", "power needs a dimensionless integer exponent from -12 to 12")
        exponent = int(other.value)
        if not self.value and exponent <= 0:
            need("undefined", "zero to a nonpositive power")
        return Qty(self.value ** exponent, tuple((k, v * exponent) for k, v in self.dims if v * exponent))

    def sqrt(self):
        if self.value < 0:
            need("undefined", "square root of a negative value")
        if any(e % 2 for _, e in self.dims):
            need("needs_review", "square root would have a fractional physical dimension")
        n, d = math.isqrt(self.value.numerator), math.isqrt(self.value.denominator)
        if n * n != self.value.numerator or d * d != self.value.denominator:
            need("needs_review", "irrational square root requires an explicit precision model")
        return Qty(Fraction(n, d), tuple((k, v // 2) for k, v in self.dims if v))


UNITS = {
    "m": (1, {"m": 1}), "s": (1, {"s": 1}), "min": (60, {"s": 1}), "h": (3600, {"s": 1}),
    "kg": (1, {"kg": 1}), "g": (Fraction(1, 1000), {"kg": 1}), "K": (1, {"K": 1}),
    "A": (1, {"A": 1}), "mol": (1, {"mol": 1}), "cd": (1, {"cd": 1}), "rad": (1, {}),
    "Hz": (1, {"s": -1}), "N": (1, {"kg": 1, "m": 1, "s": -2}),
    "Pa": (1, {"kg": 1, "m": -1, "s": -2}), "J": (1, {"kg": 1, "m": 2, "s": -2}),
    "W": (1, {"kg": 1, "m": 2, "s": -3}), "L": (Fraction(1, 1000), {"m": 3}),
    "V": (1, {"A": -1, "kg": 1, "m": 2, "s": -3}),
    "eV": (Fraction("1.602176634e-19"), {"kg": 1, "m": 2, "s": -2}),
    "percent": (Fraction(1, 100), {}), "ppm": (Fraction(1, 1_000_000), {}),
    "dimensionless": (1, {}), "count": (1, {}),
}
PREFIXES = {"da": 10, "k": 1000, "M": 10**6, "G": 10**9, "c": Fraction(1, 100),
            "m": Fraction(1, 1000), "u": Fraction(1, 10**6), "n": Fraction(1, 10**9),
            "p": Fraction(1, 10**12)}
PREFIXABLE = {"m", "g", "s", "K", "A", "mol", "cd", "Hz", "N", "Pa", "J", "W", "L", "V", "eV"}


def named_unit(name):
    if name in UNITS:
        scale, dims = UNITS[name]
        return Qty(Fraction(scale), tuple(sorted(dims.items())))
    for prefix, multiplier in PREFIXES.items():
        if name.startswith(prefix) and name[len(prefix):] in PREFIXABLE:
            base = named_unit(name[len(prefix):])
            return Qty(base.value * multiplier, base.dims)
    need("insufficient_evidence", f"unit {name!r} is not supported; document the conversion explicitly")


def unit_surface(text):
    text = text.strip().replace("µ", "u").replace("μ", "u").replace("·", "*").replace("⋅", "*")
    return re.sub("[⁰¹²³⁴⁵⁶⁷⁸⁹⁻⁺]+", lambda m: "^" + m[0].translate(SUPERSCRIPTS), text)


def parse_unit(text):
    if not isinstance(text, str) or not text.strip():
        need("insufficient_evidence", "unit is missing; use '1' only for an explicit ratio or dimensionless term")
    text = unit_surface(text)
    text = text.replace("%", "percent").replace("^", "**")
    text = re.sub(r"(?<=[A-Za-z0-9)])\s+(?=[A-Za-z(])", "*", text)
    if len(text) > 100:
        need("needs_review", "unit expression is too long")

    def unit_math(node):
        if isinstance(node, ast.Name):
            return named_unit(node.id)
        if isinstance(node, ast.Constant) and (type(node.value) is int and node.value == 1):
            return Qty(Fraction(1))
        if isinstance(node, ast.BinOp) and type(node.op) in {ast.Mult, ast.Div}:
            return unit_math(node.left).apply(OPS[type(node.op)], unit_math(node.right))
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Pow):
            power = ast.get_source_segment(text, node.right)
            return unit_math(node.left).apply("^", Qty(fraction(power)))
        need("needs_review", "unit grammar uses explicit *, /, parentheses and integer powers")

    try:
        return unit_math(ast.parse(text, mode="eval").body)
    except (SyntaxError, TypeError):
        need("needs_review", f"cannot parse unit {text!r}")


def rhs_tree(tree):
    def children(node):
        tag = node["tag"]
        kids = node.get("children", [])
        if tag in GROUPS | {"semantics", "mtd", "mtable", "mtr"} and len(kids) == 1:
            return children(kids[0])
        return kids if tag in GROUPS | {"mtd"} else [node]

    outer = children(tree)
    equals = [i for i, node in enumerate(outer) if node["tag"] == "mo" and node.get("text") == "="]
    if len(equals) != 1 or equals[0] in (0, len(outer) - 1):
        need("needs_review", "source replay requires one top-level equality with a right-hand side")
    rhs = outer[equals[0] + 1:]
    punctuation = None
    if rhs and rhs[-1]["tag"] == "mo" and rhs[-1].get("text") in {".", ",", ";"}:
        punctuation = rhs.pop()["text"]
    if not rhs:
        need("needs_review", "right-hand side is empty")
    return {"tag": "mrow", "children": rhs}, punctuation


def compile_math(node):
    tag = node["tag"]
    kids = node.get("children", [])
    if tag in GROUPS | {"semantics", "mtd"}:
        if name := upright_run(node):
            return {"symbol": name}
        return compile_row(kids)
    if tag == "mi":
        text = node["text"]
        variant = node.get("attrs", {}).get("mathvariant")
        distinct_style = variant and not (variant == "normal" and re.fullmatch(r"[A-Za-z]{2,}", text))
        return {"symbol": render(node).strip() if distinct_style else text}
    if tag == "mn":
        return {"number": node["text"]}
    if tag == "msub" and len(kids) == 2:
        return {"symbol": render(node).strip()}
    if tag in {"mfrac", "msup", "msubsup"}:
        if tag == "mfrac" and re.fullmatch(r"0+(?:\.0+)?(?:[a-z%]+)?", node.get("attrs", {}).get("linethickness", "1")):
            need("needs_review", "a barless fraction may denote a binomial or another layout")
        if tag == "msubsup" and len(kids) == 3:
            base = compile_math({"tag": "msub", "children": kids[:2]})
            return {"op": "^", "args": [base, compile_math(kids[2])]}
        if len(kids) == 2:
            return {"op": "/" if tag == "mfrac" else "^", "args": [compile_math(c) for c in kids]}
    if tag == "msqrt":
        return {"op": "sqrt", "args": [compile_row(kids)]}
    if tag == "mfenced" and len(kids) == 1:
        attrs = node.get("attrs", {})
        if (attrs.get("open", "("), attrs.get("close", ")")) in {("(", ")"), ("[", "]")}:
            return compile_math(kids[0])
    need("needs_review", f"<{tag}> is outside the scalar source-replay grammar")


def compile_row(nodes):
    tokens = []
    for node in nodes:
        if node["tag"] == "mspace":
            continue
        if node["tag"] == "mo":
            symbol = node.get("text", "")
            if symbol not in STRUCTURAL_OPERATORS:
                need("needs_review", f"unsupported scalar operator {symbol!r}")
            tokens.append(STRUCTURAL_OPERATORS[symbol])
        else:
            tokens.append(compile_math(node))

    def parse(index, minimum=1):
        if index >= len(tokens):
            need("needs_review", "missing scalar operand")
        token = tokens[index]
        index += 1
        if isinstance(token, dict):
            left = token
        elif token == "(":
            left, index = parse(index)
            if index == len(tokens) or tokens[index] != ")":
                need("needs_review", "unbalanced scalar parentheses")
            index += 1
        elif token in {"+", "-"}:
            child, index = parse(index, 3)
            left = child if token == "+" else {"op": "neg", "args": [child]}
        else:
            need("needs_review", f"unexpected scalar token {token!r}")
        while index < len(tokens):
            op = tokens[index]
            if not isinstance(op, str) or PRECEDENCE.get(op, 0) < minimum:
                break
            right, index = parse(index + 1, PRECEDENCE[op] + 1)
            left = {"op": op, "args": [left, right]}
        return left, index

    expression, end = parse(0)
    if end != len(tokens):
        need("needs_review", "adjacent terms or extra fences need explicit mathematical interpretation")
    return expression


def manual_tree(source):
    if not isinstance(source, str) or not source.strip() or len(source) > 500:
        need("needs_review", "manual scalar expression must have 1–500 characters")
    source = source.strip()

    def walk(node):
        if isinstance(node, ast.Name):
            return {"symbol": node.id}
        if isinstance(node, ast.Constant) and type(node.value) in (int, float):
            return {"number": ast.get_source_segment(source, node)}
        if isinstance(node, ast.BinOp) and type(node.op) in OPS:
            return {"op": OPS[type(node.op)], "args": [walk(node.left), walk(node.right)]}
        if isinstance(node, ast.UnaryOp) and type(node.op) in {ast.UAdd, ast.USub}:
            return {"op": "neg", "args": [walk(node.operand)]} if isinstance(node.op, ast.USub) else walk(node.operand)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "sqrt" and \
                len(node.args) == 1 and not node.keywords:
            return {"op": "sqrt", "args": [walk(node.args[0])]}
        need("needs_review", "manual arithmetic supports scalar names, literals, + - * / ** and sqrt")

    try:
        return walk(ast.parse(source, mode="eval").body)
    except SyntaxError:
        need("needs_review", "invalid manual arithmetic expression")


def decimal_string(value):
    with localcontext() as context:
        context.prec = 28
        return str(Decimal(value.numerator) / Decimal(value.denominator))


def unit_pattern(unit):
    surface = unit_surface(unit)
    if surface in {"%", "percent"}:
        return r"(?:%|percent)(?![\w*/^%])"
    pieces = re.findall(r"[a-zA-Z]+|\d+|[^\s]", surface)
    return r"\s*".join(re.escape(p) for p in pieces) + r"(?![\w*/^%])"


def unit_starts(tail):
    """Recognize a measurement suffix without treating ordinary prose as a unit."""
    tail = tail.lstrip()
    if re.match(r"%|‰|°|℃|℉|(?:percent|ppm|ppb)\b", tail, re.I):
        return True
    word = re.match(r"[A-Za-z]+", tail)
    if not word:
        return False
    try:
        named_unit(word[0])
    except CheckError:
        return False
    return word[0] not in {"dimensionless", "count"}


def verify_quantity(name, binding, quote, value, records):
    label = binding.get("source_label")
    if label is not None and (not isinstance(label, str) or not label.strip()):
        need("needs_review", f"{name}: source_label must be a literal source string")
    normalized_quote = unit_surface(" ".join(quote.split()))
    numbers = list(OBSERVED_NUMBER.finditer(normalized_quote))
    if len(numbers) > 1 and not label:
        need("insufficient_evidence", f"{name}: isolate the numeric observation or identify its source_label")
    hits = [m for m in numbers if len(m[0]) <= 45 and fraction(m[0]) == value]
    if label:
        label = unit_surface(label)
        def follows_label(match):
            prefix = normalized_quote[:match.start()]
            start = prefix.rfind(label)
            return start != -1 and not OBSERVED_NUMBER.search(prefix[start + len(label):])
        hits = [m for m in hits if follows_label(m)]
    if not hits:
        need("insufficient_evidence", f"{name}: literal {binding['value']!r} is absent from the cited quantity")
    raw_unit = binding["unit"].strip()
    tails = [unit_surface(right) for _, _, right in quote_spans(binding["evidence"], records)]
    if re.search(r"[a-zA-Z]$", normalized_quote) and any(
            re.match("[a-zA-Z]",right) for _,_,right in quote_spans(binding["evidence"],records)):
        need("insufficient_evidence",f"{name}: quote ends inside a unit or word")
    # A short quote can end at '95' in '95 %', or '5 m' in '5 m/s'.
    # Reattach every matching continuation. Ambiguous short quotes need a longer span.
    suffixes = [(normalized_quote[m.end():].lstrip(), right) for m in hits for right in tails]
    if raw_unit in {"1", "dimensionless", "count"}:
        if any(unit_starts(s or right) for s, right in suffixes):
            need("unit_mismatch", f"{name}: the full source gives a physical unit or scaled ratio")
        return
    pattern = unit_pattern(raw_unit)
    complete = []
    for suffix, right in suffixes:
        found = re.match(pattern, suffix)
        if not found:
            continue
        tail = suffix[found.end():].lstrip() or right
        complete.append(not re.match(r"[/^*·⋅%]", tail) and not unit_starts(tail))
    if complete and all(complete):
        return
    unit_ref = binding.get("unit_evidence")
    # A header can provide a unit for a bare numeric cell. An adjacent unit
    # next to a value takes precedence over a separate header citation.
    bare_numeric = all(not s and not unit_starts(right) for s, right in suffixes)
    if bare_numeric and quote_matches(unit_ref, records) and re.search(
        r"(?<!\w)" + pattern, unit_surface(unit_ref["quote"])
    ):
        return
    need("insufficient_evidence", f"{name}: {binding['unit']!r} is not bound to that value by its quote or a cited header")


def read_binding(name, binding, records, only_reported=False):
    if not isinstance(binding, dict) or binding.get("value") is None:
        need("insufficient_evidence", f"{name}: numeric input is missing")
    basis = binding.get("basis")
    ref = binding.get("evidence")
    if basis not in {"reported", "case_assumption"} or (only_reported and basis != "reported"):
        need("insufficient_evidence", f"{name}: specify whether the value is reported or a case assumption")
    if not quote_matches(ref, records):
        need("insufficient_evidence", f"{name}: quoted value cannot be read back from the chosen evidence row")
    source = records[ref["id"]]["file"]
    if basis == "reported" and source in {"case.json", "task.md"}:
        need("insufficient_evidence", f"{name}: original reported value needs a research-material locator")
    if basis == "case_assumption" and source not in {"case.json", "task.md"}:
        need("insufficient_evidence", f"{name}: case assumption must link to an actual task instruction")
    value = fraction(binding["value"])
    unit = parse_unit(binding.get("unit"))
    verify_quantity(name, binding, ref["quote"], value, records)
    return Qty(value * unit.value, unit.dims)


def replay(plan, index, records, previous=None):
    if not isinstance(plan, dict):
        return {"status": "needs_review", "reason": "numeric plan must be an object"}
    key = plan.get("formula_key")
    formula = next((f for f in index["formulas"] if f["key"] == key), None)
    output = {"formula_key": key, "status": "insufficient_evidence", "intermediates": []}
    try:
        if formula is None or not formula.get("latex"):
            need("insufficient_evidence", "a supported, located formula representation is required for source replay")
        if any(link["derived_key"] == key and link["status"]!="same_structure" for link in index["crosswalk"]):
            need("needs_review", "use the located publisher node or resolve the derived formula conflict before replay")
        output["fingerprint"] = formula["fingerprint"]
        mode = plan.get("mode", "source")
        if mode == "source" and formula["transcription"] == "structured":
            rhs, ignored = rhs_tree(apply_inherited_variants(formula["tree"]))
            expression = compile_math(rhs)
            output["ignored_trailing_punctuation"] = ignored
            output["checked_expression_scope"] = "source_right_hand_side"
        elif mode == "manual" and isinstance(plan.get("mapping_note"), str) and plan["mapping_note"].strip():
            expression = manual_tree(plan.get("expression"))
            output.update(checked_expression_scope="user_transcribed_arithmetic_only",
                          mapping_note=plan["mapping_note"])
        else:
            need("needs_review", "use supported source MathML, or provide a manual expression and mapping_note")
        output["expression"] = expression
        inputs = plan.get("inputs")
        if not isinstance(inputs, dict):
            need("insufficient_evidence", "inputs must be an object keyed by exact compiled symbol")
        bound = {}
        dependencies = {}

        def evaluate(node):
            if "number" in node:
                return Qty(fraction(node["number"]))
            if "symbol" in node:
                name = node["symbol"]
                if name not in bound:
                    item=inputs.get(name)
                    if isinstance(item,dict) and "from" in item:
                        source=(previous or {}).get(item["from"])
                        if set(item)!={"from"} or not source or source["lhs"]!=name:
                            need("insufficient_evidence",f"{name}: use an earlier step computing this exact symbol")
                        if source["file"]!=formula["source"]["file"]:
                            need("needs_review","cross-document quantities require independent evidence")
                        bound[name]=source["quantity"]
                        dependencies[name]=source["proof"]
                    else:
                        bound[name] = read_binding(name, item, records)
                return bound[name]
            args = [evaluate(child) for child in node["args"]]
            op = node["op"]
            if op == "sqrt":
                result = args[0].sqrt()
            elif op == "neg":
                result = Qty(-args[0].value, args[0].dims)
            else:
                result = args[0].apply(op, args[1])
            if max(result.value.numerator.bit_length(), result.value.denominator.bit_length()) > 8192:
                need("needs_review", "exact intermediate exceeds the arithmetic limit")
            output["intermediates"].append({"op": op, "arguments_si_exact": [str(arg.value) for arg in args],
                                            "value_si_exact": str(result.value), "dimensions_si": dict(result.dims)})
            return result

        result = evaluate(expression)
        unit = parse_unit(plan.get("result_unit"))
        if result.dims != unit.dims:
            need("unit_mismatch", "computed physical dimension disagrees with requested result_unit")
        value = result.value / unit.value
        tolerance = fraction(plan.get("absolute_tolerance", 0))
        relative = fraction(plan.get("relative_tolerance", 0))
        if min(tolerance, relative) < 0:
            need("needs_review", "comparison tolerances must be nonnegative")
        if (tolerance or relative) and ("reported" in plan) and (not quote_matches(plan.get("tolerance_evidence"), records)
                or not isinstance(plan.get("tolerance_basis"), str) or not plan["tolerance_basis"].strip()):
            need("insufficient_evidence", "nonzero tolerance needs a basis and an indexed precision or tolerance quote")
        conditional=any(b.get("basis")=="case_assumption" for k,b in inputs.items() if k in bound)
        conditional=conditional or any(x["conditional"] for x in dependencies.values())
        output.update(value=decimal_string(value), exact=str(value), unit=plan["result_unit"],
                      conditional=conditional, dependencies=dependencies,
                      value_si_exact=str(result.value), dimensions_si=dict(result.dims),
                      inputs={name: inputs[name] for name in bound})
        if "reported" not in plan:
            output["status"] = "arithmetic_only" if mode == "manual" else "computed"
            return output
        reported = read_binding("reported result", plan["reported"], records, only_reported=True)
        if result.dims != reported.dims:
            need("unit_mismatch", "computed and reported units have different dimensions")
        difference = abs(result.value - reported.value) / unit.value
        limit = max(tolerance, relative * abs(reported.value / unit.value))
        status = "matched" if not difference else "within_stated_tolerance" if difference <= limit else "deviation"
        output.update(status="arithmetic_only" if mode == "manual" else status, comparison_verdict=status,
                      reported=plan["reported"], absolute_difference=decimal_string(difference),
                      comparison_limit=decimal_string(limit),
                      reported_in_result_unit=decimal_string(reported.value/unit.value),
                      difference_unit=plan["result_unit"],
                      reported_over_computed=str(reported.value/result.value) if result.value else None,
                      comparison_scope="conditional_on_case_assumptions" if conditional else "reported_values")
        if tolerance or relative:
            output.update(tolerance_basis=plan["tolerance_basis"], tolerance_evidence=plan["tolerance_evidence"])
    except (CheckError, ArithmeticError, RecursionError, KeyError, ValueError, TypeError) as error:
        output.update(status=getattr(error, "status", "needs_review"), reason=str(error))
    return output


def replay_steps(plan, index, records):
    """Compose scalar equations only with explicit earlier-step references and source-bound inputs."""
    if not isinstance(plan,dict) or "steps" not in plan:
        return replay(plan,index,records)
    entries=plan["steps"]
    if not isinstance(entries,list) or not 1<=len(entries)<=40:
        raise ValueError("steps must contain 1..40 source computations")
    previous,results={},{}
    for item in entries:
        if not isinstance(item,dict) or not isinstance(item.get("id"),str) or not item["id"] or item["id"] in results:
            raise ValueError("each step needs a unique nonempty string id")
        if item.get("mode","source")!="source":
            raise ValueError("chaining requires unmodified source equations")
        step=item["id"]
        result=replay(item,index,records,previous)
        results[step]=result
        if result["status"] not in {"computed","matched","within_stated_tolerance","deviation"}:
            continue
        f=next(x for x in index["formulas"] if x["key"]==result["formula_key"])
        lhs=f["latex"].split("=",1)[0].strip()
        q=Qty(Fraction(result["value_si_exact"]),tuple(sorted(result["dimensions_si"].items())))
        previous[step]={"file":f["source"]["file"],"lhs":lhs,"quantity":q,
            "proof":{"step":step,"key":f["key"],"conditional":result["conditional"],
                     "value_si_exact":result["value_si_exact"],"dimensions_si":dict(q.dims)}}
    return {"status":"evaluated" if len(previous)==len(entries) else "partial",
            "steps":results,"deviations":[k for k,v in results.items() if v["status"]=="deviation"]}
