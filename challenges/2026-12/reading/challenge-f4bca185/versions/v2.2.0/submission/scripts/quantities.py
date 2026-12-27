from dataclasses import dataclass, replace
from decimal import Decimal, InvalidOperation, ROUND_HALF_EVEN, ROUND_HALF_UP, localcontext
from fractions import Fraction
import json
from pathlib import Path
import re
import unicodedata


class RuleError(ValueError):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


SPACE = str.maketrans({" ": " ", " ": " ", " ": " ", "−": "-", "’": "'"})
SUPER = "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻"
SUPER_MAP = str.maketrans(SUPER, "0123456789+-")
NUMBER = r"[+-]?(?:(?:[0-9]+(?:[ ',.][0-9]+)*)|(?:[.,][0-9]+))(?:\s*(?:(?:[eE]\s*[+-]?[0-9]+)|(?:[×x*]\s*10\s*\^\s*[+-]?[0-9]+)))?"
SCALAR = re.compile(rf"({NUMBER})")
RANGE = re.compile(rf"({NUMBER})\s*(?:–|—|~|～|至|\.\.|(?i:to)|-)\s*({NUMBER})")
PLUS_MINUS = re.compile(rf"({NUMBER})\s*(?:±|\+/-)\s*({NUMBER})")
PAREN_UNCERTAINTY = re.compile(rf"({NUMBER})\s*\((\d{{1,10}})\)\s*(?:(?:[eE]|[×x*]\s*10\s*\^)\s*([+-]?\d+))?")
GROUP_POWER = re.compile(r"(\(.+\)|[\[(].+[\])])\s*(?:[eE]|[×x*]\s*10\s*\^)\s*([+-]?\d+)")
LIMIT = re.compile(rf"(<=|>=|≤|≥|<|>|≈)\s*({NUMBER})")
UNIT_START = re.compile(r"[A-Za-z°ΔµμΩÅ%‰℃℉]|\((?=[A-Za-z°ΔµμΩÅ])")
ATOM = re.compile(r"[A-Za-z°Å%‰_]+|[0123456789]+|[()[\]*/^+-]")
LOCALES = {
    "en": (".", [",", " ", "'"]),
    "en-us": (".", [",", " ", "'"]),
    "en-gb": (".", [",", " ", "'"]),
    "dot": (".", [",", " ", "'"]),
    "zh": (".", [",", " "]),
    "zh-cn": (".", [",", " "]),
    "de": (",", [".", " "]),
    "de-de": (",", [".", " "]),
    "comma": (",", [".", " "]),
    "fr": (",", [" "]),
    "fr-fr": (",", [" "]),
    "c": (".", []),
}


def expand_superscripts(text):
    return re.sub(rf"[{SUPER}]+", lambda m: ("" if text[m.start()-1:m.start()] == "^" else "^") + m[0].translate(SUPER_MAP), text)


def normalize_number(raw):
    text = unicodedata.normalize("NFKC", expand_superscripts(raw)).translate(SPACE).strip()
    # A flattened JATS <sup>−4</sup> can follow the explicit multiplication-by-ten mark.
    return re.sub(r"([×x*]\s*10)([+-]\d+)(?![\d.])", r"\1^\2", text)


def locale_parameters(locale, mantissa):
    if isinstance(locale, dict):
        dec = locale.get("decimal", locale.get("decimal_separator"))
        group = locale.get("group", locale.get("group_separator", locale.get("thousands_separator", [])))
        if group == "":
            group = []
        group = [group] if isinstance(group, str) else group
        if dec not in (".", ",") or not isinstance(group, list) or any(
            not isinstance(g, str) or len(g) != 1 or g.translate(SPACE) not in "., '" or g.translate(SPACE) == dec
            for g in group
        ):
            raise RuleError("invalid_locale", "Declare a decimal mark and valid, distinct grouping marks.")
        return dec, list(dict.fromkeys(g.translate(SPACE) for g in group))
    key = str(locale or "auto").strip().casefold().replace("_", "-")
    key = {"decimal-comma":"comma", "comma-decimal":"comma", "decimal-dot":"dot",
           "dot-decimal":"dot", ".":"dot", ",":"comma"}.get(key, key)
    if key in LOCALES:
        return LOCALES[key]
    if key != "auto":
        raise RuleError("unknown_locale", f"Number format not configured: {locale}")
    if "," in mantissa and "." in mantissa:
        decimal = "." if mantissa.rfind(".") > mantissa.rfind(",") else ","
        return decimal, ["," if decimal == "." else "."]
    marker = "," if "," in mantissa else "."
    if mantissa.count(marker) > 1:
        return ("," if marker == "." else "."), [marker]
    if re.fullmatch(rf"[1-9]\d{{0,2}}{re.escape(marker)}\d{{3}}", mantissa):
        raise RuleError("ambiguous_number", f"Provide the source locale for {mantissa}.")
    return marker, [" ", "'"]


def number(raw, locale):
    if isinstance(raw, bool):
        raise RuleError("invalid_number", "A Boolean is not a measurement.")
    if isinstance(raw, (int, float, Decimal)):
        value = Decimal(str(raw))
    elif isinstance(raw, str):
        text = normalize_number(raw)
        text = re.sub(r"\s*[×x*]\s*10\s*\^\s*([+-]?\d+)\s*$", r"e\1", text)
        match = re.fullmatch(r"([+-]?)([0-9., ']+?)(?:\s*[eE]\s*([+-]?\d+))?", text)
        if not match:
            raise RuleError("invalid_number", f"Invalid number: {raw}")
        sign, mantissa, exponent = match.groups()
        decimal, grouping = locale_parameters(locale, mantissa)
        integer, mark, fraction = mantissa.partition(decimal)
        if mark and not re.fullmatch(r"\d+", fraction):
            raise RuleError("invalid_number", f"Invalid fractional part: {raw}")
        used = [g for g in grouping if g in integer]
        if used:
            if len(used) != 1 or not re.fullmatch(
                rf"\d{{1,3}}(?:{re.escape(used[0])}\d{{3}})+", integer
            ):
                raise RuleError("invalid_grouping", f"Invalid thousands grouping: {raw}")
            integer = integer.replace(used[0], "")
        if not re.fullmatch(r"\d*", integer) or not (integer or fraction):
            raise RuleError("invalid_number", f"Invalid digits: {raw}")
        try:
            if exponent is not None and (len(exponent.lstrip("+-")) > 4 or abs(int(exponent)) > 250):
                raise RuleError("unsupported_number", f"Exponent outside supported range: {raw}")
            value = Decimal(sign + (integer or "0") + ("." + fraction if mark else "") + ("e" + exponent if exponent else ""))
        except InvalidOperation as exc:
            raise RuleError("invalid_number", f"Invalid number: {raw}") from exc
    else:
        raise RuleError("invalid_number", f"Unsupported number type: {type(raw).__name__}")
    if not value.is_finite() or abs(value.adjusted()) > 250 or len(value.as_tuple().digits) > 100:
        raise RuleError("unsupported_number", f"Nonfinite or unsupported magnitude/precision: {raw}")
    return value


@dataclass(frozen=True)
class Amount:
    kind: str
    value: Decimal | None = None
    low: Decimal | None = None
    high: Decimal | None = None
    uncertainty: Decimal | None = None
    qualifier: str | None = None
    inline_unit: str | None = None


def bound_amount(low, high, locale, qualifier=None):
    lower, upper = number(low, locale), number(high, locale)
    if upper < lower:
        raise RuleError("reversed_range", "Range bounds appear in reverse order.")
    return Amount("range", low=lower, high=upper, qualifier=qualifier)


def text_amount(text, locale):
    normalized = normalize_number(text)
    if match := GROUP_POWER.fullmatch(normalized):
        # A multiplier outside brackets applies to the whole expression, including its SD.
        group, exponent = match.groups()
        if group.startswith("(") and group.endswith(")") and (
                PLUS_MINUS.fullmatch(group[1:-1].strip()) or RANGE.fullmatch(group[1:-1].strip())):
            group = group[1:-1].strip()
        if GROUP_POWER.fullmatch(group):
            raise RuleError("unsupported_number", "Verify nested multipliers.")
        inner = text_amount(group, locale)
        scale = number("1e" + exponent, "c")
        with localcontext() as work:
            work.prec = 110
            values = {k: number(getattr(inner, k) * scale, "c") for k in ("value", "low", "high", "uncertainty")
                      if getattr(inner, k) is not None}
        return replace(inner, **values)
    if match := PLUS_MINUS.fullmatch(normalized):
        return Amount("uncertainty", number(match[1], locale), uncertainty=number(match[2], locale))
    if match := PAREN_UNCERTAINTY.fullmatch(normalized):
        magnitude = number(match[1] + ("e" + match[3] if match[3] else ""), locale)
        error = Decimal(match[2]).scaleb(magnitude.as_tuple().exponent)
        return Amount("uncertainty", magnitude, uncertainty=error)
    if match := LIMIT.fullmatch(normalized):
        operator = {"≤": "<=", "≥": ">="}.get(match[1], match[1])
        kind = "scalar" if operator == "≈" else "limit"
        return Amount(kind, number(match[2], locale), qualifier=operator)
    if match := RANGE.fullmatch(normalized):
        return bound_amount(match[1], match[2], locale)
    if normalized[:1] in ("[", "(") and normalized[-1:] in ("]", ")"):
        inner = normalized[1:-1]
        sep = None
        if inner.count(";") == 1:
            sep = ";"
        elif inner.count(",") == 1 and (", " in inner or locale_parameters(locale, "")[0] != ","):
            sep = ","
        if sep and inner.count(sep) == 1:
            low, high = inner.split(sep)
            return bound_amount(low, high, locale, normalized[0] + normalized[-1])
    return Amount("scalar", number(normalized, locale))


def with_qualifier(result, qualifier):
    if qualifier is None or qualifier == "":
        return result
    op = str(qualifier).strip()
    op = {"≤": "<=", "≥": ">=", "≃": "≈"}.get(op, op)
    if op == result.qualifier:
        return result
    if result.qualifier is None and result.kind == "range" and op in ("[]", "[)", "()", "(]"):
        return replace(result, qualifier=op)
    if result.qualifier is None and result.kind == "scalar" and op in ("=", "<", "<=", ">", ">=", "≈"):
        return result if op == "=" else replace(result, kind="scalar" if op == "≈" else "limit", qualifier=op)
    raise RuleError("conflicting_qualifier", "Unrecognized or contradictory separate and literal qualifiers.")


def parse_amount(raw, locale, uncertainty=None, qualifier=None):
    if isinstance(raw, dict):
        low, high = raw.get("lower", raw.get("min")), raw.get("upper", raw.get("max"))
        structured_unit = raw.get("unit")
        structured_uncertainty = raw.get("uncertainty")
        if low is not None or high is not None:
            if low is None or high is None:
                raise RuleError("incomplete_range", "Both range bounds are required.")
            if raw.get("value") not in (None, ""):
                raise RuleError("ambiguous_range", "Point estimate and bounds coexist. Check whether bounds are a CI.")
            result = bound_amount(low, high, locale)
        else:
            result = parse_amount(raw.get("value"), locale)
        result = with_qualifier(result, raw.get("qualifier"))
        if structured_unit and result.inline_unit and result.inline_unit != structured_unit:
            raise RuleError("conflicting_units", "Structured and inline units disagree.")
        result = replace(result, inline_unit=structured_unit or result.inline_unit)
        result = attach_uncertainty(result, structured_uncertainty, locale)
    elif isinstance(raw, str):
        try:
            result = text_amount(raw, locale)
        except RuleError as original:
            if original.code in ("ambiguous_number", "invalid_grouping", "unknown_locale", "invalid_locale", "reversed_range"):
                raise
            stripped = raw.strip()
            if len(stripped) > 300:
                raise RuleError("unsupported_number", "The value contains an oversized expression; check the reported cell.")
            # Prefer the longest valid value expression. An exponent e or ×10 belongs to the value.
            for start in reversed(list(UNIT_START.finditer(stripped))):
                index = start.start()
                try:
                    parsed = text_amount(stripped[:index].strip(), locale)
                except RuleError as exc:
                    if exc.code != "invalid_number":
                        raise
                    continue
                result = replace(parsed, inline_unit=stripped[index:].strip())
                break
            else:
                raise original
    else:
        result = Amount("scalar", number(raw, locale))
    return with_qualifier(attach_uncertainty(result, uncertainty, locale), qualifier)


def attach_uncertainty(amount, raw, locale):
    uncertainty = amount.uncertainty
    if raw is not None and raw != "":
        other = number(raw, locale)
        if amount.kind not in ("scalar", "uncertainty"):
            raise RuleError("unsupported_uncertainty", "Keep interval uncertainty for manual review.")
        if uncertainty is not None and other != uncertainty:
            raise RuleError("conflicting_uncertainty", "Inline and separate uncertainty disagree.")
        uncertainty = other
        amount = replace(amount, kind="uncertainty", uncertainty=other)
    if uncertainty is not None and uncertainty < 0:
        raise RuleError("negative_uncertainty", "Uncertainty must be nonnegative.")
    return amount


@dataclass(frozen=True)
class Unit:
    dim: tuple
    factor: Fraction
    offset: Fraction = Fraction(0)


def unit_text(raw):
    if not isinstance(raw, str):
        raise RuleError("unknown_unit", f"Unit must be text: {raw}")
    text = unicodedata.normalize("NFC", expand_superscripts(raw)).translate(SPACE)
    return text.strip().replace("μ", "u").replace("µ", "u").replace("⋅", "*").replace("∙", "*").replace("·", "*").replace("×", "*").replace("⁄", "/").replace("−", "-")


class UnitCatalog:
    def __init__(self, path):
        settings = json.loads(Path(path).read_text(encoding="utf-8"))
        self.version = settings["version"]
        self.axes = settings["dimensions"]
        self.aliases = settings["aliases"]
        self.prefixes = {k: Fraction(v) for k, v in settings["prefixes"].items()}
        self.units = {}
        self.prefixable = set()
        for symbol, item in settings["units"].items():
            dims = tuple(item["dim"].get(axis, 0) for axis in self.axes)
            self.units[symbol] = Unit(dims, Fraction(item["factor"]), Fraction(item.get("offset", 0)))
            if item.get("prefix"):
                self.prefixable.add(symbol)

    def atom(self, symbol):
        name = self.aliases.get(symbol, symbol)
        if name in self.units:
            return self.units[name]
        for prefix in (name[:2], name[:1]):
            base = self.aliases.get(name[len(prefix):], name[len(prefix):])
            if prefix in self.prefixes and base in self.prefixable:
                definition = self.units[base]
                return Unit(definition.dim, self.prefixes[prefix] * definition.factor)
        raise RuleError("unknown_unit", f"Unrecognized unit symbol: {symbol}")

    def parse(self, raw):
        expr = unit_text(raw)
        expr = self.aliases.get(expr, expr)
        if not expr or len(expr) > 180:
            raise RuleError("unknown_unit", f"Empty or oversized unit expression: {raw}")
        expr = re.sub(r"\b([A-Za-z]+)([+-]\d{1,2}|[234])\b", r"\1^\2", expr)
        expr = re.sub(r"(?<=[A-Za-zÅ%‰0-9)])\s+(?=[A-Za-z°Å%‰(])", "*", expr)
        expr = re.sub(r"\s+", "", expr)
        tokens = ATOM.findall(expr)
        if "".join(tokens) != expr or len(tokens) > 55:
            raise RuleError("unknown_unit", f"Unsupported unit expression: {raw}")
        return UnitExpression(self, tokens, raw).parse()

    def conversion(self, source, target, difference=False):
        if difference:
            source = {"°C": "delta_degC", "°F": "delta_degF"}.get(self.aliases.get(unit_text(source), unit_text(source)), source)
            target = {"°C": "delta_degC", "°F": "delta_degF"}.get(self.aliases.get(unit_text(target), unit_text(target)), target)
        src, dst = self.parse(source), self.parse(target)
        if src.dim != dst.dim:
            raise RuleError("incompatible_unit", f"Different dimensions: {source} and {target}")
        return src.factor / dst.factor, (src.offset - dst.offset) / dst.factor


class UnitExpression:
    def __init__(self, catalog, tokens, source):
        self.catalog = catalog
        self.tokens = tokens
        self.index = 0
        self.source = source

    def peek(self):
        return self.tokens[self.index] if self.index < len(self.tokens) else None

    def take(self):
        token = self.peek()
        if token is None:
            raise RuleError("unknown_unit", f"Incomplete unit expression: {self.source}")
        self.index += 1
        return token

    def term(self):
        token = self.take()
        if token == "(":
            unit = self.expression()
            if self.take() != ")":
                raise RuleError("unknown_unit", f"Unbalanced unit expression: {self.source}")
        elif token not in ("*", "/", "^", ")", "+", "-", "[", "]"):
            unit = self.catalog.atom(token)
        else:
            raise RuleError("unknown_unit", f"Unexpected unit token: {token}")
        if self.peek() == "^":
            self.take()
            sign = -1 if self.peek() == "-" else 1
            if self.peek() in ("-", "+"):
                self.take()
            exponent = self.take()
            if not exponent.isdigit() or len(exponent) > 2 or int(exponent) > 12 or unit.offset:
                raise RuleError("unsupported_unit_power", f"Unsupported unit exponent or offset: {self.source}")
            power = sign * int(exponent)
            return Unit(tuple(power * item for item in unit.dim), unit.factor ** power)
        return unit

    def expression(self):
        left = self.term()
        while self.peek() in ("*", "/"):
            operator = self.take()
            right = self.term()
            if left.offset or right.offset:
                raise RuleError("affine_compound", "Use an explicit differential temperature unit in a product.")
            sign = 1 if operator == "*" else -1
            dim = tuple(a + sign * b for a, b in zip(left.dim, right.dim))
            left = Unit(dim, left.factor * right.factor ** sign)
        return left

    def parse(self):
        result = self.expression()
        if self.peek() is not None:
            raise RuleError("unknown_unit", f"Unparsed unit expression: {self.source}")
        return result


def convert_amount(amount, factor, offset):
    def convert(value, base):
        return None if value is None else Fraction(value) * factor + base
    return {
        "kind": amount.kind,
        "qualifier": amount.qualifier,
        "value": convert(amount.value, offset),
        "lower": convert(amount.low, offset),
        "upper": convert(amount.high, offset),
        "uncertainty": convert(amount.uncertainty, 0),
    }


def format_measurement(value, policy):
    if value is None:
        return None
    rounding = ROUND_HALF_UP if policy.get("rounding") == "half_up" else ROUND_HALF_EVEN
    places, figures = policy.get("decimal_places"), policy.get("significant_figures")
    with localcontext() as work:
        work.prec = 380
        decimal = Decimal(value.numerator) / Decimal(value.denominator)
        if decimal and abs(decimal.adjusted()) > 290:
            raise RuleError("unsupported_result", "Converted magnitude exceeds JSON numeric interchange range.")
        if places is not None:
            rounded = decimal.quantize(Decimal(1).scaleb(-places), rounding=rounding)
        elif figures is not None:
            rounded = decimal.quantize(Decimal(1).scaleb(decimal.adjusted() - figures + 1), rounding=rounding)
        else:
            # An exact finite result keeps all its digits. A repeating fraction gets 34 significant digits.
            finite_denominator = value.denominator
            for divisor in (2, 5):
                while finite_denominator % divisor == 0:
                    finite_denominator //= divisor
            if finite_denominator == 1:
                rounded = decimal.normalize()
            else:
                work.prec = 34
                rounded = +decimal
        return format(rounded, "f")


def json_number(text):
    if text is None:
        return None
    return int(text) if "." not in text else float(text)


def scales(amount):
    return {key: str(value) for key, value in {
        "value": amount.value, "lower": amount.low, "upper": amount.high, "uncertainty": amount.uncertainty
    }.items() if value is not None}
