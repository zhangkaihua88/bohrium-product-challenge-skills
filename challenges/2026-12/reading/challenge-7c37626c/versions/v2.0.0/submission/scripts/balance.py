"""Solve one scalar equality exactly, checking units and the *uncleared* equality."""
from dataclasses import dataclass
from fractions import Fraction


def solve(left, right, target, scale, evaluate, merge_dims, need, out):
    # k is a dimensionless reading in result_unit. The target in SI is scale*k.
    # Keep numerator and denominator separate, including every domain restriction.
    zero, one = Fraction(0), Fraction(1)

    def poly(*terms):
        values = list(terms)
        while len(values) > 1 and values[-1] == 0:
            values.pop()
        if len(values) > 9 or any(max(v.numerator.bit_length(), v.denominator.bit_length()) > 4096 for v in values):
            need("needs_review", "intermediate polynomial exceeds the exact arithmetic budget")
        return tuple(values)

    def mul(a, b):
        values = [zero] * (len(a) + len(b) - 1)
        for i, x in enumerate(a):
            for j, y in enumerate(b):
                values[i + j] += x * y
        return poly(*values)

    def add(a, b, sign):
        values = [zero] * max(len(a), len(b))
        for i, x in enumerate(a):
            values[i] += x
        for i, y in enumerate(b):
            values[i] += sign * y
        return poly(*values)

    @dataclass(frozen=True)
    class Term:
        numerator: tuple
        denominator: tuple
        dims: tuple

    def contains(node):
        return node.get("symbol") == target or any(contains(x) for x in node.get("args", []))

    constraints = []
    def reduce(node, path):
        if not contains(node):
            q = evaluate(node)
            return Term((q.value,), (one,), q.dims)
        if node.get("symbol") == target:
            return Term((zero, scale.value), (one,), scale.dims)
        op = node["op"]
        if op not in ("neg", "+", "-", "*", "/"):
            need("needs_review", f"target occurs under {op}: branch selection is outside linear replay")
        a = reduce(node["args"][0], path + ".1")
        if op == "neg":
            return Term(tuple(-x for x in a.numerator), a.denominator, a.dims)
        b = reduce(node["args"][1], path + ".2")
        if op in {"+", "-"}:
            if a.dims != b.dims:
                need("unit_mismatch", f"{path} requires like dimensions")
            numerator = add(mul(a.numerator, b.denominator), mul(b.numerator, a.denominator),
                            1 if op == "+" else -1)
            return Term(numerator, mul(a.denominator, b.denominator), a.dims)
        if op == "/":
            if b.numerator == (zero,):
                need("undefined", f"{path}.2 is identically zero")
            constraints.append((path + ".2", b.numerator))
            return Term(mul(a.numerator, b.denominator), mul(a.denominator, b.numerator),
                        merge_dims(a.dims, b.dims, -1))
        return Term(mul(a.numerator, b.numerator), mul(a.denominator, b.denominator),
                    merge_dims(a.dims, b.dims, 1))

    if not (contains(left) or contains(right)):
        need("needs_review", "solve_for is absent from the equation; use an exact compiled key")
    a, b = reduce(left, "L"), reduce(right, "R")
    if a.dims != b.dims:
        need("unit_mismatch", "the two sides differ in dimension under the proposed target unit")
    lhs, rhs = mul(a.numerator, b.denominator), mul(b.numerator, a.denominator)
    reduced = add(lhs, rhs, -1)
    def terms(p):
        return [str(x) for x in p]

    step = {"target": target, "si_per_unit": str(scale.value), "target_dimensions_si": dict(scale.dims),
            "convention": "k = target in result_unit; coefficients ascending from k^0; L - R = 0 after clearing",
            "left_cleared": terms(lhs), "right_cleared": terms(rhs), "difference": terms(reduced),
            "nonzero": [{"path": path, "coefficients": terms(p)} for path, p in constraints]}
    out["isolation"] = step
    if len(reduced) > 2:
        need("needs_review", "nonlinear equality after clearing: check roots and admissible intervals separately")
    if len(reduced) == 1:
        if not reduced[0]:
            need("underdetermined", "identity on its domain: the data do not determine a unique target")
        need("no_solution", "inconsistent equality on the original domain")
    k = -reduced[0] / reduced[1]
    step["candidate"] = str(k)
    for item, (path, constraint) in zip(step["nonzero"], constraints):
        value = sum(c*k**i for i,c in enumerate(constraint))
        item["at_candidate"] = str(value)
        if not value:
            need("undefined", f"cleared solution violates the original nonzero condition at {path}")
    return type(scale)(k * scale.value, scale.dims)
