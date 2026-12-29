#!/usr/bin/env python3
"""Clean one documented research table and reconcile it against its source."""
import argparse
from collections import Counter, defaultdict
import csv
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, localcontext
from fractions import Fraction
import hashlib
import io
import json
from pathlib import Path
import re
import shutil
import sys
import tempfile


VERSION = '2.2.0'
SCHEMA = 'research-clean/bundle-v2.2'
TYPES = {'text', 'number', 'integer', 'date', 'datetime'}
NULL_STATES = {'missing', 'not_applicable', 'not_measured', 'censored', 'invalid', 'unresolved'}
NUMERIC = {'number', 'integer'}
PLAIN_NUMBER = re.compile(r'[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?\Z')
FULLWIDTH = str.maketrans('０１２３４５６７８９＋－．，Ｅｅ', '0123456789+-.,Ee')
SUPERSCRIPTS = str.maketrans('⁰¹²³⁴⁵⁶⁷⁸⁹⁻⁺', '0123456789-+')


def require(condition, message):
    if not condition:
        raise ValueError(message)


def unique_pairs(pairs):
    obj = {}
    for key, value in pairs:
        require(key not in obj, f'Duplicate JSON key {key!r}')
        obj[key] = value
    return obj


def read_json(text, lexical=False):
    def nonfinite(value):
        raise ValueError(f'Non-finite JSON token {value}')

    options = {'parse_float': str, 'parse_int': str} if lexical else {'parse_float': str}
    return json.loads(text, object_pairs_hook=unique_pairs, parse_constant=nonfinite, **options)


def write_json(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, allow_nan=False, indent=2) + '\n',
                    encoding='utf-8', newline='\n')


def emit(obj):
    # ASCII stdout also works in a Windows console with an older code page.
    print(json.dumps(obj, ensure_ascii=True, indent=2))


def digest(data):
    return hashlib.sha256(data).hexdigest()


def text(value):
    if value is None:
        return ''
    if isinstance(value, bool):
        return 'true' if value else 'false'
    return str(value)


def load_table(blob, filename, options):
    filename = filename.lower()
    fmt = options.get('format', 'jsonl' if filename.endswith('.jsonl') else
                      'json' if filename.endswith('.json') else 'delimited')
    encoding = options.get('encoding', 'utf-8-sig')
    recovery = options.get('encoding_errors', 'strict')
    require(recovery in {'strict', 'replace'}, 'encoding_errors must be strict or replace')
    replaced_bytes = False
    try:
        data = blob.decode(encoding, errors='strict')
    except UnicodeDecodeError:
        if recovery == 'strict':
            raise
        data = blob.decode(encoding, errors='replace')
        replaced_bytes = True
    require('\0' not in data, 'Decoded data contain NUL. Check the encoding or input format.')
    rows = []
    ignored = []
    specified = options.get('columns', [])
    if fmt in {'csv', 'tsv', 'delimited'}:
        delimiter = options.get('delimiter', '\t' if fmt == 'tsv' or filename.endswith('.tsv') else ',')
        delimiter = '\t' if delimiter == r'\t' else delimiter
        require(isinstance(delimiter, str) and len(delimiter) == 1, 'delimiter must be one character')
        ragged = options.get('ragged_rows', 'error')
        require(ragged in {'error', 'quarantine'}, 'ragged_rows must be error or quarantine')
        skip = options.get('skip_lines', 0)
        require(type(skip) is int and skip >= 0, 'skip_lines must be a nonnegative integer')
        stream = io.StringIO(data, newline='')
        for _ in range(skip):
            require(stream.readline() != '', 'skip_lines exceeds the number of physical lines')
        dialect = {'delimiter': delimiter, 'strict': True}
        if options.get('quotechar') is not None:
            dialect['quotechar'] = options['quotechar']
        reader = csv.reader(stream, **dialect)
        columns = specified if options.get('header', True) is False else next(reader, None)
        if columns is None:
            columns = specified
        if specified:
            require(columns == specified, 'Input header differs from the declared columns')
        if options.get('header', True) is False:
            require(columns, 'Headerless input requires declared columns')
        end = reader.line_num + skip
        for values in reader:
            start = end + 1
            end = reader.line_num + skip
            if not values:
                ignored.append(start)
                continue
            locator = {'line_start': start, 'line_end': end}
            if len(values) != len(columns):
                require(ragged == 'quarantine',
                        f'Data record {len(rows) + 1}, lines {start}–{end}: expected {len(columns)} cells, found {len(values)}')
                rows.append(({**locator, 'expected_fields': len(columns), 'observed_fields': len(values)}, values))
            else:
                rows.append((locator, dict(zip(columns, values))))
        parsing = {'format': 'delimited', 'encoding': encoding, 'delimiter': delimiter, 'skip_lines': skip, 'ragged_rows': ragged}
    elif fmt in {'json', 'jsonl'}:
        if fmt == 'jsonl':
            records = [(dict(line=line), read_json(value, lexical=True))
                       for line, value in enumerate(data.split('\n'), 1) if value.strip()]
        else:
            values = read_json(data, lexical=True)
            key = options.get('records_key')
            if key is not None:
                require(isinstance(values, dict) and key in values, f'Missing JSON records key {key!r}')
                values = values[key]
            require(isinstance(values, list), 'JSON table must be an array of records')
            pointer = '/' + str(key).replace('~', '~0').replace('/', '~1') if key is not None else ''
            records = [(dict(pointer=f'{pointer}/{idx}'), row) for idx, row in enumerate(values)]
        columns = specified or (list(records[0][1]) if records and isinstance(records[0][1], dict) else [])
        for locator, row in records:
            require(isinstance(row, dict) and set(row) == set(columns), f'Unexpected JSON row fields at {locator}')
            require(all(value is None or isinstance(value, (str, bool)) for value in row.values()),
                    f'Nested cell at {locator}; extract a flat table with source locations first')
            rows.append((locator, row))
        parsing = {'format': fmt, 'encoding': encoding}
    else:
        raise ValueError(f'Unsupported input format {fmt!r}; extract a documented flat table first')
    require(isinstance(columns, list) and bool(columns) and all(isinstance(c, str) and c.strip() for c in columns),
            'No usable header. Supply declared columns for an empty or headerless table.')
    require(len(set(columns)) == len(columns), 'The source has duplicate header names')
    aliases = options.get('header_aliases', {})
    require(isinstance(aliases, dict) and set(aliases) <= set(columns), 'header_aliases names unknown columns')
    mapped = [aliases.get(col, col) for col in columns]
    require(all(isinstance(col, str) and col.strip() and '\ufffd' not in col for col in mapped),
            'Blank or corrupted output header. Supply an explicit, documented header mapping.')
    require(len(set(mapped)) == len(mapped), 'Header mapping has a collision')
    layout = {'source_fields': columns, 'fields': mapped, 'header_aliases': aliases, 'encoding_errors': recovery,
              'decoded_with_replacements': replaced_bytes,
              'ignored_empty_lines': ignored, **parsing}
    return layout, rows


def finite(value):
    value = str(value)
    require(len(value) <= 256 and PLAIN_NUMBER.fullmatch(value) is not None, f'Invalid decimal {value!r}')
    result = Decimal(value)
    require(result.is_finite() and abs(result.as_tuple().exponent) <= 1000,
            'Decimal exponent outside supported exact range [-1000, 1000]')
    return result


def number(value, spec):
    if spec.get('fullwidth'):
        value = value.translate(FULLWIDTH)
    if spec.get('unicode_minus'):
        value = value.replace('−', '-')
    if spec.get('scientific_x10'):
        value = re.sub(r'\s*[×x]\s*10\s*\^?\s*([+\-−0-9⁰¹²³⁴⁵⁶⁷⁸⁹⁻⁺]+)$',
                       lambda match: 'e' + match[1].translate(SUPERSCRIPTS).replace('−', '-'), value)
    decimal = spec.get('decimal', '.')
    group = spec.get('group')
    mantissa, *tail = re.split('[eE]', value)
    require(len(tail) <= 1, 'More than one exponent marker')
    blocks = mantissa.split(decimal)
    require(len(blocks) <= 2, 'More than one decimal separator')
    whole = blocks[0]
    frac = blocks[1] if len(blocks) == 2 else ''
    if group and group in whole:
        require(re.fullmatch(r'[+-]?[0-9]{1,3}(?:' + re.escape(group) + r'[0-9]{3})+', whole) is not None,
                'Invalid digit grouping')
        whole = whole.replace(group, '')
    require(re.fullmatch(r'[+-]?[0-9]*', whole) is not None and re.fullmatch(r'[0-9]*', frac) is not None,
            'Number does not match declared decimal/group separators')
    plain = whole + ('.' + frac if len(blocks) == 2 else '')
    return finite(plain + ('e' + tail[0] if tail else ''))


def declared_offset(value):
    require(value == 'Z' or re.fullmatch(r'[+-](?:[01][0-9]|2[0-3]):[0-5][0-9]', value) is not None,
            'assume_offset must be Z or a signed HH:MM offset')
    if value == 'Z':
        return timezone.utc
    minutes = (int(value[1:3]) * 60 + int(value[4:])) * (1 if value[0] == '+' else -1)
    return timezone(timedelta(minutes=minutes))


def timestamp(value, spec):
    kind = spec['type']
    require(not re.search(r'\d:\d{2}[.,][0-9]{7}', value), 'Timestamp has more than six fractional digits')
    choices = []
    for pattern in spec.get('formats', ['iso']):
        try:
            if pattern == 'iso':
                if kind == 'date':
                    parsed = date.fromisoformat(value)
                else:
                    require(re.match(r'[0-9]{4}-[0-9]{2}-[0-9]{2}[T ][0-9]{2}:[0-9]{2}', value),
                            'ISO datetime needs an explicit time')
                    parsed = datetime.fromisoformat(value.removesuffix('Z') + '+00:00' if value.endswith('Z') else value)
            else:
                parsed = datetime.strptime(value, pattern)
                if kind == 'date':
                    parsed = parsed.date()
            if kind == 'datetime':
                assume = spec.get('assume_offset')
                if parsed.utcoffset() is None and assume:
                    parsed = parsed.replace(tzinfo=declared_offset(assume))
                require(not spec.get('require_offset', False) or parsed.utcoffset() is not None,
                        'Timestamp offset not supplied')
                if spec.get('utc'):
                    require(parsed.utcoffset() is not None, 'UTC needs an explicit source offset')
                    parsed = parsed.astimezone(timezone.utc)
            iso = parsed.isoformat()
            choices.append(iso.replace('+00:00', 'Z') if spec.get('utc') else iso)
        except (ValueError, OverflowError):
            continue
    require(len(set(choices)) == 1, 'Unparseable, ambiguous or timezone-incomplete date/time')
    return choices[0]


def merge_rule(base, override):
    result = {k: v for k, v in base.items() if k not in {'select_by', 'by'}}
    for k, v in override.items():
        result[k] = {**result.get(k, {}), **v} if k in {'missing', 'aliases'} else v
    return result


def qc_limits(rules, field):
    require(isinstance(rules, dict) and rules.get('basis') and ('min' in rules or 'max' in rules),
            f'{field}: QC requires bounds and a basis')
    lower = finite(rules['min']) if 'min' in rules else None
    upper = finite(rules['max']) if 'max' in rules else None
    require(lower is None or upper is None or lower <= upper, f'{field}: QC minimum exceeds maximum')
    return lower, upper


def exceeds(value, limits):
    lower, upper = limits
    return (lower is not None and value < lower) or (upper is not None and value > upper)


def check_spec(spec, field, headers):
    require(isinstance(spec, dict) and bool(spec.get('basis')), f'{field}: a rule basis is required')
    known = {'type', 'basis', 'trim', 'collapse_whitespace', 'case', 'aliases', 'allowed', 'missing', 'missing_casefold',
             'censor', 'decimal', 'group', 'unicode_minus', 'fullwidth', 'scientific_x10', 'unit', 'qc', 'on_invalid',
             'formats', 'require_offset', 'assume_offset', 'utc', 'select_by', 'by', 'numeric_missing',
             'missing_minus_variants'}
    require(set(spec) <= known, f'{field}: unrecognized rule keys {sorted(set(spec) - known)}')
    kind = spec.get('type')
    require(kind in TYPES, f'{field}: field type must be one of {sorted(TYPES)}')
    require(spec.get('on_invalid', 'null') in {'null', 'retain'}, f'{field}: unknown on_invalid policy')
    require(spec.get('case', 'preserve') in {'preserve', 'lower', 'upper', 'casefold'}, f'{field}: invalid case policy')
    for key in ('aliases', 'missing'):
        require(isinstance(spec.get(key, {}), dict) and all(isinstance(v, str) for v in spec.get(key, {}).values()),
                f'{field}: {key} must map strings to strings')
    require(set(spec.get('missing', {}).values()) <= NULL_STATES - {'invalid', 'unresolved'},
            f'{field}: invalid declared missing category')
    require(type(spec.get('missing_minus_variants', False)) is bool,
            f'{field}: missing_minus_variants must be boolean')
    if spec.get('missing_minus_variants'):
        require(kind in NUMERIC, f'{field}: minus variants only apply to numeric fields')
        codes = spec.get('missing', {})
        for token, state in codes.items():
            if token.startswith('−'):
                require(codes.get('-' + token[1:], state) == state,
                        f'{field}: conflicting typographic and ASCII minus codes')
    if 'numeric_missing' in spec:
        markers = spec['numeric_missing']
        require(kind in NUMERIC and isinstance(markers, dict)
                and set(markers.values()) <= NULL_STATES - {'invalid', 'unresolved', 'censored'}
                and len({finite(k) for k in markers}) == len(markers),
                f'{field}: numeric_missing needs unique decimal codes mapped to absence states')
    require(isinstance(spec.get('censor', []), list) and all(isinstance(prefix, str) and prefix for prefix in spec.get('censor', [])),
            f'{field}: censor must contain nonempty prefixes')
    if spec.get('missing_casefold'):
        cases = [token.casefold() for token in spec.get('missing', {})]
        require(len(cases) == len(set(cases)), f'{field}: case-folded missing tokens collide')
    if kind in NUMERIC:
        decimal, group = spec.get('decimal', '.'), spec.get('group')
        require(decimal in {'.', ','} and group in {None, '.', ',', ' ', '\u00a0', '\u202f', "'"} and group != decimal,
                f'{field}: ambiguous decimal/group separators')
    if unit := spec.get('unit'):
        require(kind in NUMERIC and isinstance(unit, dict) and isinstance(unit.get('target'), str) and unit['target'],
                f'{field}: unit requires a numeric field and target label')
        unit_column = unit.get('column')
        require(unit_column is None or unit_column in headers and unit_column != field,
                f'{field}: missing or invalid unit column')
        require(unit_column or unit.get('default') or unit.get('embedded'), f'{field}: source unit requires a column, default or suffix')
        require(isinstance(unit.get('from', {}), dict), f'{field}: unit.from must be an object')
        require(type(unit.get('normalize_censored_label', False)) is bool, f'{field}: normalize_censored_label must be boolean')
        for label, conversion in unit.get('from', {}).items():
            require(isinstance(conversion, dict) and bool(conversion.get('basis')), f'{field}: unit {label!r} needs a basis')
            factor = finite(conversion.get('factor', '1'))
            offset = finite(conversion.get('offset', '0'))
            require(factor > 0, f'{field}: factor must be positive')
            require(label != unit['target'] or (factor == 1 and offset == 0), f'{field}: target unit can only map to itself')
            if anchor := conversion.get('anchor'):
                require(isinstance(anchor, dict) and {'source', 'target'} <= set(anchor), f'{field}: malformed conversion anchor')
                source_point, target_point = finite(anchor['source']), finite(anchor['target'])
                require(Fraction(source_point) * Fraction(factor) + Fraction(offset) == Fraction(target_point),
                        f'{field}: unit {label!r} disagrees with its supplied conversion anchor')
        if unit.get('default'):
            require(unit['default'] in {unit['target'], *unit.get('from', {})}, f'{field}: default unit has no rule')
    if qc := spec.get('qc'):
        require(kind in NUMERIC and isinstance(qc, dict) and qc.get('action', 'flag') in {'flag', 'null'},
                f'{field}: QC requires a numeric field and flag or null action')
        if 'min' in qc or 'max' in qc:
            qc_limits(qc, field)
        if 'censor_bound' in qc:
            qc_limits(qc['censor_bound'], f'{field}/censor_bound')
        require(any(key in qc for key in ('min', 'max', 'censor_bound')), f'{field}: QC has no limits')
    if spec.get('assume_offset'):
        declared_offset(spec['assume_offset'])


def resolved_fields(fields):
    """Share the unit definition, never the numeric, missing or QC policy."""
    resolved = {}
    for name, rule in fields.items():
        if 'unit_of' not in rule:
            resolved[name] = rule
            continue
        owner = fields.get(rule['unit_of'], {})
        require(name != rule['unit_of'] and owner.get('type') in NUMERIC and 'unit_of' not in owner
                and not {'select_by', 'by', 'unit'} & rule.keys(),
                f'{name}: unit_of requires an independent numeric owner and no other unit or selector rules')
        spread = rule.get('difference', False)
        require(type(spread) is bool, f'{name}: difference must be boolean')

        def inherited(spec):
            unit = spec.get('unit')
            require(unit and unit.get('column'), f'{name}: unit_of requires a companion unit column')
            if not spread:
                return unit
            # A standard deviation or other difference scales but has no origin shift.
            conversions = {label: {'factor': conv.get('factor', '1'), 'basis': [conv['basis'], rule['basis']]}
                           for label, conv in unit.get('from', {}).items()}
            return {**unit, 'from': conversions}

        entry = {k: v for k, v in rule.items() if k not in {'unit_of', 'difference'}}
        if 'select_by' in owner:
            entry['select_by'] = owner['select_by']
            entry['by'] = {k: {'unit': inherited(merge_rule(owner, v))} for k, v in owner['by'].items()}
        else:
            entry['unit'] = inherited(owner)
        resolved[name] = entry
    return resolved


def check_plan(plan, headers):
    require(isinstance(plan, dict) and plan.get('version') == 1, 'Rule plan requires version 1')
    known = {'version', 'source', 'input', 'fields', 'dedupe', 'report_by', 'checks', 'catalog', 'sources', 'view'}
    require(set(plan) <= known, f'Unrecognized plan keys {sorted(set(plan) - known)}')
    fields = plan.get('fields', {})
    require(isinstance(fields, dict) and set(fields) <= set(headers), 'Field rules refer to absent columns')
    fields = resolved_fields(fields)
    reserved = defaultdict(set)
    unit_options = defaultdict(list)
    for field, spec in fields.items():
        check_spec(spec, field, headers)
        alternatives = [spec]
        if selector := spec.get('select_by'):
            require(selector in headers and selector != field and not fields.get(selector, {}).get('select_by'),
                    f'{field}: selector needs an independent field')
            require(spec.get('type') in NUMERIC and fields.get(selector, {}).get('type', 'text') not in NUMERIC,
                    f'{field}: use a text metric selector for a numeric field')
            require(isinstance(spec.get('by'), dict) and spec['by'], f'{field}: metric-specific rules missing')
            for name, override in spec['by'].items():
                require(isinstance(override, dict), f'{field}: rule for {name!r} must be an object')
                combined = merge_rule(spec, override)
                require(combined.get('type') in NUMERIC, f'{field}: metric overrides require a numeric type')
                check_spec(combined, f'{field}/{name}', headers)
                alternatives.append(combined)
        for entry in (alternatives[1:] if spec.get('select_by') else alternatives):
            if col := entry.get('unit', {}).get('column'):
                reserved[col].add(field)
                unit_options[col].append(entry)
    for col, owners in reserved.items():
        require(col not in fields, f'{col}: a unit column cannot also have an independent field rule')
        if len(owners) > 1:
            require(all(alt.get('on_invalid') != 'retain' for alt in unit_options[col]),
                    f'{col}: raw invalid numbers cannot be retained under a shared converted label')
    require(all(spec.get('select_by') not in reserved for spec in fields.values()), 'A row-unit column cannot select metric rules')
    report_by = plan.get('report_by', [])
    require(isinstance(report_by, list) and set(report_by) <= set(headers), 'report_by contains unknown fields')
    checks = plan.get('checks', [])
    require(isinstance(checks, list) and len(set(checks)) == len(checks)
            and all(fields.get(k, {}).get('type') in NUMERIC for k in checks),
            'checks must list numeric fields with declared rules')
    if dedupe := plan.get('dedupe'):
        for name in ('key', 'compare'):
            values = dedupe.get(name, headers if name == 'compare' else [])
            require(isinstance(values, list) and len(set(values)) == len(values) and values and set(values) <= set(headers),
                    f'dedupe.{name} must list known unique fields')
        require(dedupe.get('keep') in {'first', 'last', 'all'} and bool(dedupe.get('basis')),
                'dedupe requires a keep decision and basis')
        conflict = dedupe.get('on_conflict', 'retain')
        require(conflict in {'retain', 'first', 'last', 'ranked', 'distinct', 'best_valid'}, 'Invalid dedupe.on_conflict policy')
        if conflict != 'retain':
            require(bool(dedupe.get('conflict_basis')), 'Conflict removal needs explicit work-order evidence')
        if conflict == 'best_valid':
            needed = dedupe.get('required')
            require(isinstance(needed, list) and needed and set(needed) <= set(fields)
                    and set(needed) <= set(dedupe.get('compare', headers))
                    and dedupe['keep'] in {'first', 'last'},
                    'best_valid requires ruled fields in required and compare, and a first/last decision')
        else:
            require('required' not in dedupe, 'dedupe.required is only for best_valid')
        if conflict == 'ranked' or conflict == 'best_valid' and 'rank' in dedupe:
            order = dedupe.get('rank', {})
            require(order.get('field') in headers and isinstance(order.get('order'), list) and order['order']
                    and len(set(order['order'])) == len(order['order']), 'ranked requires unique ordered field values')
    return fields


def add_event(row, field, code, after, basis, **details):
    before = row['clean'].get(field) if field is not None else None
    row['events'].append({'field': field, 'code': code, 'before': before, 'after': after,
                          'basis': basis, **details})
    if field is not None:
        row['clean'][field] = after


def invalid(row, field, code, spec, detail):
    state = 'unresolved' if code in {'unknown_unit', 'unknown_metric', 'unit_conflict', 'encoding_replacement'} else 'invalid'
    row['states'][field] = state
    after = row['clean'][field] if spec.get('on_invalid') == 'retain' else ''
    add_event(row, field, code, after, spec['basis'], detail=detail, review=True)


def unit_plan(token, row, spec):
    unit = spec.get('unit')
    if not unit:
        return token, None, None, None
    column = unit.get('column')
    # Other values in this row may already have rewritten the *output* label.
    label = row['source_cells'][column].strip() if column else ''
    target = unit['target']
    candidates = {} if unit.get('listed_only') else {target: {'factor': '1', 'basis': spec['basis']}}
    candidates.update(unit.get('from', {}))
    if unit.get('embedded'):
        for suffix in sorted(candidates, key=len, reverse=True):
            if token.endswith(suffix) and len(token) > len(suffix):
                remainder = token[:-len(suffix)].rstrip()
                try:
                    number(remainder, spec)
                except ValueError:
                    continue
                if label and label != suffix:
                    first_mapping, second_mapping = candidates.get(label), candidates.get(suffix)
                    relevant = ('factor', 'offset')
                    require(first_mapping and second_mapping and all(finite(first_mapping.get(k, '1' if k == 'factor' else '0'))
                            == finite(second_mapping.get(k, '1' if k == 'factor' else '0')) for k in relevant),
                            f'Conflicting row unit {label!r} and embedded unit {suffix!r}')
                token, label = remainder, suffix
                break
    label = label or unit.get('default')
    return token, label, target, candidates.get(label)


def convert_exact(original, conversion):
    factor = finite(conversion.get('factor', '1')) if conversion else Decimal(1)
    offset = finite(conversion.get('offset', '0')) if conversion else Decimal(0)
    # Both the mantissa length and exponent are bounded by finite(), so this context can hold the exact result.
    with localcontext() as context:
        context.prec = 4096
        converted = original if factor == 1 else original * factor
        if offset:
            converted += offset
    return converted, factor, offset


def update_label(row, field, spec, target, basis):
    column = spec.get('unit', {}).get('column')
    if column and row['clean'][column] != target:
        add_event(row, column, 'unit_label', target, basis, value_field=field)
        row['states'][column] = 'valid'


def transform_censor(row, field, token, prefix, spec):
    bound = token[len(prefix):].strip()
    unit = spec.get('unit', {})
    reported_unit = row['source_cells'].get(unit.get('column'), unit.get('default'))
    details = {'comparator': prefix, 'reported_bound': bound, 'parsed_bound': None, 'source_unit': reported_unit}
    conversion = None
    bound_value = None
    try:
        magnitude, label, target, conversion = unit_plan(bound, row, spec)
        original = number(magnitude, spec)
        details['parsed_bound'] = format(original, 'f')
        details['source_unit'] = label if label is not None else reported_unit
        if target:
            require(conversion is not None, f'No documented conversion from {label!r} to {target!r}')
            converted, factor, offset = convert_exact(original, conversion)
            details.update(canonical_bound=format(converted, 'f'), target_unit=target, factor=str(factor),
                           offset=str(offset), conversion_basis=conversion['basis'])
            bound_value = converted
        else:
            bound_value = original
    except (ValueError, InvalidOperation) as error:
        details.update(review=True, detail=str(error))
    row['states'][field] = 'censored'
    add_event(row, field, 'censored', '', spec['basis'], **details)
    if unit.get('normalize_censored_label') and 'canonical_bound' in details:
        update_label(row, field, spec, details['target_unit'], conversion['basis'])
    bound_qc = spec.get('qc', {}).get('censor_bound')
    if bound_qc and bound_value is not None and exceeds(bound_value, qc_limits(bound_qc, field)):
        add_event(row, field, 'censor_bound_out_of_range', '', bound_qc['basis'], review=True,
                  minimum=bound_qc.get('min'), maximum=bound_qc.get('max'), compared_bound=format(bound_value, 'f'),
                  unit=details.get('target_unit'), comparator=prefix)


def transform_num(row, field, token, spec):
    kind = spec['type']
    try:
        token, label, target, conversion = unit_plan(token, row, spec)
    except ValueError as error:
        invalid(row, field, 'unit_conflict', spec, str(error))
        return
    try:
        original = number(token, spec)
    except (ValueError, InvalidOperation) as error:
        invalid(row, field, 'invalid_number', spec, str(error))
        return
    # Numeric codes apply in the source representation, never after conversion.
    for marker, state in spec.get('numeric_missing', {}).items():
        if original == finite(marker):
            row['states'][field] = state
            add_event(row, field, state, '', spec['basis'], raw_token=row['source_cells'][field],
                      numeric_code=marker, source_unit=label)
            return
    if target and conversion is None:
        invalid(row, field, 'unknown_unit', spec, f'No documented conversion from {label!r} to {target!r}')
        return
    converted, factor, offset = convert_exact(original, conversion)
    if kind == 'integer':
        if converted != converted.to_integral_value():
            invalid(row, field, 'invalid_integer', spec, 'Value is non-integral in its target unit')
            return
        converted = converted.to_integral_value()
    normalized = format(original, 'f')
    if original.is_zero():
        row['source_numeric_zero'].append(field)
    if normalized != row['clean'][field]:
        add_event(row, field, 'numeric_format', normalized, spec['basis'])
    result = format(converted, 'f')
    if conversion and (label != target or factor != 1 or offset):
        add_event(row, field, 'unit_conversion', result, conversion['basis'], source_unit=label, target_unit=target,
                  factor=str(factor), offset=str(offset), source_exponent=original.as_tuple().exponent)
    elif normalized != result:
        add_event(row, field, 'numeric_format', result, spec['basis'])
    if conversion:
        update_label(row, field, spec, target, conversion['basis'])
    if converted.is_zero():
        row['numeric_zero'].append(field)
    qc = spec.get('qc', {})
    lower = qc.get('min')
    upper = qc.get('max')
    if (lower is not None or upper is not None) and exceeds(converted, qc_limits(qc, field)):
        null = qc.get('action') == 'null'
        add_event(row, field, 'out_of_range', '' if null else result, qc['basis'],
                  minimum=lower, maximum=upper, unit=target, action='null' if null else 'flag')
        if null:
            row['states'][field] = 'invalid'
            if field in row['numeric_zero']:
                row['numeric_zero'].remove(field)


def transform(row, field, base):
    raw = row['clean'][field]
    spec = base
    if '\ufffd' in raw:
        invalid(row, field, 'encoding_replacement', spec, 'Replacement character in source cell, see the raw bytes in the snapshot')
        return
    if selector := base.get('select_by'):
        metric = row['clean'][selector]
        row['quantities'][field] = {'metric': metric}
        if metric not in base['by']:
            invalid(row, field, 'unknown_metric', spec, f'No field rule for {selector}={metric!r}')
            return
        spec = merge_rule(base, base['by'][metric])
    if unit := spec.get('unit'):
        column = unit.get('column')
        info = row['quantities'].setdefault(field, {})
        info.update(target=unit['target'], column=column,
                    raw_unit=row['source_cells'].get(column, unit.get('default')))
        if column:
            target = row['_targets'].setdefault(column, unit['target'])
            require(target == unit['target'], f"Row {row['row']} has incompatible target units for {column}")
    token = raw.strip()
    marker = token.casefold() if spec.get('missing_casefold') else token
    missing = spec.get('missing', {})
    if spec.get('missing_casefold'):
        missing = {key.casefold(): value for key, value in missing.items()}
    # A permissive number parser must not silently widen literal absence codes.
    if (marker not in missing and spec.get('missing_minus_variants')
            and re.fullmatch(r'[-−][0-9]+(?:[.,][0-9]+)?', marker)):
        alternate = ('-' if marker[0] == '−' else '−') + marker[1:]
        if alternate in missing:
            marker = alternate
    if marker not in missing and missing and spec.get('unit', {}).get('embedded'):
        unit = spec['unit']
        for suffix in sorted({unit['target'], *unit.get('from', {})}, key=len, reverse=True):
            if not token.endswith(suffix):
                continue
            stem = token[:-len(suffix)]
            name = stem.strip().casefold() if spec.get('missing_casefold') else stem.strip()
            if name in missing and stem and stem[-1].isspace():
                label = row['source_cells'].get(unit.get('column'), '').strip()
                if label and label != suffix:
                    invalid(row, field, 'unit_conflict', spec, 'Marker suffix conflicts with the unit column')
                    return
                marker = name
                break
    if marker in missing or token == '':
        state = missing.get(marker, 'missing')
        row['states'][field] = state
        add_event(row, field, state, '', spec['basis'], raw_token=raw)
        return
    for prefix in sorted(spec.get('censor', []), key=len, reverse=True):
        if token.startswith(prefix):
            transform_censor(row, field, token, prefix, spec)
            return
    kind = spec['type']
    row['states'][field] = 'valid'
    if kind in NUMERIC:
        row['numeric_fields'].append(field)
        transform_num(row, field, token, spec)
    elif kind in {'date', 'datetime'}:
        try:
            value = timestamp(token, spec)
        except ValueError as error:
            invalid(row, field, 'invalid_timestamp', spec, str(error))
            return
        if value != raw:
            add_event(row, field, 'timestamp_format', value, spec['basis'])
    else:
        value = token if spec.get('trim') else raw
        if spec.get('collapse_whitespace'):
            value = ' '.join(value.split())
        case = spec.get('case', 'preserve')
        if case != 'preserve':
            value = getattr(value, case)()
        value = spec.get('aliases', {}).get(value, value)
        if 'allowed' in spec and value not in spec['allowed']:
            invalid(row, field, 'unknown_category', spec, f'No documented category for {value!r}')
        elif value != raw:
            add_event(row, field, 'text_normalization', value, spec['basis'])


def bound_labels(row, plan, headers):
    """A projected limit and its sole displayed unit must be in the same scale."""
    view = plan.get('view', {})
    if not view:
        return {}
    terms = set(view.values())
    extras = {t.removeprefix('@') for t in terms if t not in headers}
    labels = {}
    for event in row['events']:
        if 'canonical_bound' not in event:
            continue
        field = event['field']
        col = row['quantities'][field].get('column')
        if (col in terms and field + '.bound' in extras and field + '.bound_unit' not in extras
                and event['target_unit'] != row['clean'][col]):
            labels[col] = event['target_unit']
    return labels


def fingerprint(row, fields):
    values = []
    for field in fields:
        state = row['states'][field]
        value = row['clean'][field]
        if field in row.get('display_units', {}):
            state, value = 'valid', row['display_units'][field]
        quantity = row['quantities'].get(field, {})
        context = (quantity.get('metric'), quantity.get('target'))
        if state == 'valid' and field in row['numeric_fields']:
            value = Decimal(value)
        elif state == 'censored':
            details = next(event for event in row['events'] if event['field'] == field and event['code'] == 'censored')
            bound = details.get('canonical_bound', details.get('parsed_bound'))
            value = (details.get('comparator'), Decimal(bound) if bound is not None else
                     details.get('reported_bound', details.get('raw_token')), details.get('target_unit', details.get('source_unit')))
        elif state in {'invalid', 'unresolved'}:
            # Even equal raw numbers can be physically different. QC may have
            # blanked both and rewritten both labels to the same target.
            value = (row['source_cells'][field], quantity.get('raw_unit'))
            if state == 'unresolved':
                value = (value, row['row'])
        values.append((state, value, context))
    return tuple(values)


def select_valid(audit, spec, fields):
    """Choose an eligible representative only when the order explicitly requires one."""
    rank = spec.get('rank', {})
    priority = {s: i for i, s in enumerate(rank.get('order', []))}
    compare = spec.get('compare', [c for c in fields if c != rank.get('field')])
    key, required = spec['key'], spec['required']
    groups, results = defaultdict(list), []

    def exclude(row, reason, disposition='ineligible', review=False, winner=None):
        row['disposition'] = disposition
        row['exclusion'] = reason
        row['representative'] = winner
        add_event(row, None, 'excluded', None, spec['conflict_basis'],
                  reason=reason, representative=winner, review=review)

    for row in audit:
        if row['disposition'] == 'quarantined':
            continue
        bad = [k for k in key if row['states'][k] != 'valid' or not row['clean'][k].strip()]
        if bad:
            exclude(row, 'incomplete_key:' + ','.join(bad), review=True)
            continue
        groups[fingerprint(row, key)].append(row)
        reasons = []
        for col in required:
            state = row['states'][col]
            events = [e for e in row['events'] if e['field'] == col]
            if any(e['code'] == 'out_of_range' for e in events):
                reasons.append(col + ':out_of_range')
            elif state != 'valid' or not row['clean'][col].strip():
                code = next((e['code'] for e in events if e.get('review')), state)
                reasons.append(col + ':' + (code if code != 'valid' else 'empty'))
        if reasons:
            exclude(row, ','.join(reasons))
        elif rank and (row['states'][rank['field']] != 'valid' or row['clean'][rank['field']] not in priority):
            exclude(row, 'unranked:' + rank['field'], review=True)

    for members in groups.values():
        valid = [r for r in members if r['disposition'] == 'kept']
        if rank and valid:
            best = min(priority[r['clean'][rank['field']]] for r in valid)
            top = [r for r in valid if priority[r['clean'][rank['field']]] == best]
        else:
            top = valid
        top_ids = {r['row'] for r in top}
        # A lower-ranked disagreement cannot disqualify an unambiguous best version.
        differing = [c for c in compare if len({fingerprint(r, [c]) for r in top}) > 1]
        winner = top[0 if spec['keep'] == 'first' else -1]['row'] if top and not differing else None
        for row in valid:
            if row['row'] not in top_ids:
                exclude(row, 'lower_priority', 'removed_conflict', winner=winner)
            elif differing:
                exclude(row, 'tied_conflict:' + ','.join(differing), 'held_conflict', review=True)
            elif row['row'] != winner:
                exclude(row, 'equivalent_copy', 'removed_equivalent', winner=winner)
        if len(members) < 2:
            continue
        gid = 'g' + str(len(results) + 1)
        for row in members:
            row['group'] = gid
            if row['disposition'] == 'ineligible' and winner is not None:
                row['representative'] = winner
                row['events'][-1]['representative'] = winner
        if winner is not None:
            chosen = next(r for r in top if r['row'] == winner)
            add_event(chosen, None, 'selected_valid', None, spec['conflict_basis'], group=gid)
        results.append({'id': gid, 'key': {k: members[0]['clean'][k] for k in key},
                        'members': [r['row'] for r in members], 'eligible': [r['row'] for r in valid],
                        'top_rank': [r['row'] for r in top], 'survivors': [] if winner is None else [winner],
                        'conflict': bool(differing), 'different_fields': differing,
                        'decision': 'best_valid', 'basis': spec['conflict_basis']})
    return results


def deduplicate(audit, spec, fields):
    if not spec:
        return []
    if spec.get('on_conflict') == 'best_valid':
        return select_valid(audit, spec, fields)
    groups = defaultdict(list)
    for row in audit:
        if row['disposition'] == 'quarantined':
            continue
        key = spec['key']
        unusable = [col for col in key if row['states'][col] != 'valid' or not row['clean'][col].strip()]
        if unusable:
            for field in unusable:
                add_event(row, field, 'unusable_key', row['clean'][field], spec['basis'], review=True)
            continue
        groups[fingerprint(row, key)].append(row)
    result = []
    for key, rows in groups.items():
        if len(rows) < 2:
            continue
        compare = spec.get('compare', fields)
        differing = [field for field in compare if len({fingerprint(row, [field]) for row in rows}) > 1]
        conflict = bool(differing)
        decision = spec.get('on_conflict', 'retain') if conflict else spec['keep']
        basis = spec.get('conflict_basis', spec['basis']) if conflict else spec['basis']
        variants = defaultdict(list)
        for member in rows:
            variants[fingerprint(member, compare)].append(member)
        if decision == 'distinct':
            pick = spec['keep']
            ids = {variant[0 if pick == 'first' else -1]['row'] for variant in variants.values()}
            kept = [row for row in rows if pick == 'all' or row['row'] in ids]
        elif decision == 'first':
            kept = rows[0:1]
        elif decision == 'last':
            kept = rows[-1:]
        elif decision == 'ranked':
            rule = spec['rank']
            priorities = {value: i for i, value in enumerate(rule['order'])}
            ranks = [priorities.get(row['clean'][rule['field']], len(priorities)) for row in rows]
            best = min(ranks)
            winners = [row for row, rank in zip(rows, ranks) if rank == best]
            kept = winners if len(winners) == 1 and best < len(priorities) else rows
        else:
            kept = rows
        codes = 'conflicting_key' if conflict else 'equivalent_key'
        members = [row['row'] for row in rows]
        survivors = [row['row'] for row in kept]
        group = {'id': f'g{len(result) + 1}', 'key': {field: str(pair[1]) for field, pair in zip(spec['key'], key)},
                 'members': members, 'survivors': survivors, 'conflict': conflict, 'different_fields': differing,
                 'decision': decision, 'basis': basis}
        if decision == 'distinct':
            group['per_variant'] = spec['keep']
            group['variants'] = [[row['row'] for row in variant] for variant in variants.values()]
        retained = set(survivors)
        if decision == 'distinct':
            for variant in variants.values():
                selected = next(r['row'] for r in variant if r['row'] in retained)
                for alt in variant:
                    if alt['row'] not in retained:
                        alt['representative'] = selected
        for row in rows:
            row['group'] = group['id']
            removed = row['row'] not in retained
            equivalent = not conflict or decision == 'distinct'
            code = 'equivalent_key' if removed and equivalent else codes
            add_event(row, None, code, None, basis, group=group['id'], review=conflict and not removed and len(kept) > 1)
            if removed:
                row['disposition'] = 'removed_equivalent' if equivalent else 'removed_conflict'
        result.append(group)
    return result


def bind_catalog(plan, rows, header, name):
    """Compile the supplied conversion table, preserving a basis for each pair."""
    spec = plan['catalog']
    field = spec['field']
    rule = plan.get('fields', {}).get(field, {'type': 'number', 'basis': name})
    require(not {'by', 'select_by', 'unit', 'unit_of', 'qc'} & rule.keys(),
            'Catalog values must not duplicate explicit metric, unit or QC rules')
    aliases = spec.get('columns', {})
    keys = ('metric', 'unit', 'target', 'factor', 'offset', 'min', 'max', 'action')
    require(set(aliases) <= set(keys), 'Unknown dictionary column selector')
    cols = {k: aliases.get(k, k) for k in keys}
    require(set(aliases.values()) <= set(header) and all(cols[k] in header for k in keys[:3]),
            'Map dictionary metric, unit and target, and check all column names')
    require(len(set(cols.values())) == len(cols), 'Dictionary column mapping is not one-to-one')
    by = {}
    for place, row in rows:
        ref = name + ':' + source_position(place)
        require(isinstance(row, dict), f'{ref}: malformed rule')
        items = {k: text(row.get(v)).strip() for k, v in cols.items()}
        code, label, target = (items[k] for k in keys[:3])
        require(code and label and target and not any('\ufffd' in s for s in items.values()),
                f'{ref}: missing or damaged metric/unit definition')
        require(label == target or items['factor'] or items['offset'], f'{ref}: conversion unspecified')
        conv = {'factor': items['factor'] or '1', 'offset': items['offset'] or '0', 'basis': ref}
        qc = {k: items[k] for k in ('min', 'max') if items[k]}
        action = items['action'] or spec.get('action', 'flag')
        require(action in {'flag', 'null'}, f'{ref}: unsupported QC action')
        if code not in by:
            by[code] = {'basis': [rule['basis'], ref],
                        'unit': {'column': spec['unit'], 'target': target, 'from': {},
                                 'listed_only': True, 'embedded': spec.get('embedded', False),
                                 'normalize_absent': spec.get('normalize_absent', False),
                                 'normalize_censored_label': spec.get('normalize_censored_label', True)}}
            if qc:
                by[code]['qc'] = {**qc, 'basis': ref, 'action': action}
        entry = by[code]
        previous = entry.get('qc', {})
        require(target == entry['unit']['target'] and label not in entry['unit']['from'],
                f'{ref}: conflicting target or repeated source unit for {code!r}')
        require(previous.get('action', action) == action and
                all((k in previous) == (k in qc) and (k not in qc or finite(previous[k]) == finite(qc[k]))
                    for k in ('min', 'max')), f'{ref}: inconsistent metric QC limits')
        entry['unit']['from'][label] = conv
    require(by, 'Empty conversion dictionary')
    return {**plan, 'fields': {**plan.get('fields', {}), field: {**rule, 'select_by': spec['metric'], 'by': by}}}


def source_position(loc):
    start = str(loc.get('line_start', loc.get('line', loc.get('pointer'))))
    if loc.get('line_end') != loc.get('line_start'):
        return start + '-' + str(loc['line_end'])
    return start


def read_sources(data, plan, dictionary):
    paths = [Path(p) for p in (data if isinstance(data, (tuple, list)) else [data])]
    require(paths, 'No source tables')
    existing = paths[0].name in {'main.csv', 'cleaned.csv'} and (paths[0].parent / 'manifest.json').is_file()
    if len(paths) == 1 and dictionary is None and (not plan.get('sources') or existing):
        return source_input(paths[0], plan)
    files, records = {}, []
    if dictionary is not None:
        paths.append(Path(dictionary))
    require(len({p.name for p in paths}) == len(paths), 'Use distinct source basenames')
    for idx, path in enumerate(paths, 1):
        role = 'dictionary' if dictionary is not None and idx == len(paths) else 'table'
        ext = path.suffix if re.fullmatch(r'\.[a-zA-Z0-9]{1,12}', path.suffix) else '.bin'
        key = f'{role}-{idx:03d}{ext}'
        require(not (path.name in {'main.csv','cleaned.csv'} and (path.parent / 'manifest.json').is_file()),
                'Use raw sources for multi-file imports')
        files[key] = path.read_bytes()
        records.append({'role': role, 'file': path.name, 'snapshot': key, 'sha256': digest(files[key])})
    return json.dumps(records, ensure_ascii=False).encode('utf8'), 'sources.json', files


def read_inputs(blob, filename, plan, assets):
    if not assets:
        require(not plan.get('catalog') and not plan.get('sources'), 'Supply the declared inputs and dictionary')
        layout, records = load_table(blob, filename, plan.get('input', {}))
        return layout, records, plan
    items = read_json(blob.decode('utf8'))
    require({rec['snapshot'] for rec in items} == set(assets) and len(items) == len(assets),
            'Unexpected input snapshot inventory')
    sources, merged = {}, []
    seen_dictionary = False
    for item in items:
        name = item['file']
        data = assets[item['snapshot']]
        require(digest(data) == item['sha256'], f'{name}: input changed')
        if item['role'] == 'dictionary':
            require(plan.get('catalog') and not seen_dictionary, 'Provide one declared catalog')
            options = plan['catalog'].get('input', {})
            layout, rows = load_table(data, name, options)
            require(not layout['decoded_with_replacements'], 'Do not infer corrupted dictionary rules')
            rows = [(loc, dict(zip(layout['fields'], (r[c] for c in layout['source_fields'])))) if isinstance(r, dict)
                    else (loc, r) for loc, r in rows]
            plan = bind_catalog(plan, rows, layout['fields'], name)
            seen_dictionary = True
            continue
        options = {**plan.get('input', {}), **plan.get('sources', {}).get(name, {})}
        layout, rows = load_table(data, name, options)
        require(not sources or set(layout['fields']) == set(next(iter(sources.values()))['fields']),
                f'{name}: incompatible fields after header_aliases; do not stack unrelated tables')
        require(name not in sources, 'Repeated source name')
        sources[name] = layout
        merged.extend(({**loc, 'file': name}, row) for loc, row in rows)
    require(sources and seen_dictionary == bool(plan.get('catalog')), 'Check source and dictionary declarations')
    require(set(plan.get('sources', {})) <= sources.keys(), 'Unknown source in sources mapping')
    headers = next(iter(sources.values()))['fields']
    return {'fields': headers, 'source_fields': headers, 'sources': sources,
            'decoded_with_replacements': any(d['decoded_with_replacements'] for d in sources.values())}, merged, plan


def source_cells(layout, loc, row):
    actual = layout['sources'][loc['file']] if 'sources' in layout else layout
    return {field: text(row[origin]) for field, origin in zip(actual['fields'], actual['source_fields'])}


def process(plan, layout, records):
    headers = layout['fields']
    fields = check_plan(plan, headers)
    stages = sorted(fields, key=lambda col: fields[col]['type'] in NUMERIC)
    per_file = {}
    for name, options in plan.get('sources', {}).items():
        locale = {k: options[k] for k in ('decimal', 'group') if k in options}
        specs = {k: ({**v, **locale} if v['type'] in NUMERIC else v) for k, v in fields.items()}
        for field, rule in specs.items():
            if rule['type'] in NUMERIC:
                check_spec(rule, field, headers)
        per_file[name] = specs
    audit = []
    for index, (locator, raw) in enumerate(records, 1):
        if isinstance(raw, list):
            basis = 'Parsed source record width differs from the declared table header'
            audit.append({'row': index, 'source': locator, 'raw': raw, 'source_cells': {}, 'clean': {}, 'states': {},
                          'numeric_fields': [], 'source_numeric_zero': [], 'numeric_zero': [], 'output_row': None,
                          'disposition': 'quarantined', 'group': None,
                          'events': [{'field': None, 'code': 'row_width_mismatch', 'before': None, 'after': None,
                                      'basis': basis, 'review': True}]})
            continue
        cells = source_cells(layout, locator, raw)
        row = {'row': index, 'source': locator, 'raw': raw, 'source_cells': cells, 'clean': cells.copy(),
               'states': {key: 'valid' if value != '' else 'missing' for key, value in cells.items()},
               'numeric_fields': [], 'source_numeric_zero': [], 'numeric_zero': [], 'events': [], 'disposition': 'kept',
               'output_row': None, 'group': None, 'quantities': {}, '_targets': {}}
        active = per_file.get(locator.get('file'), fields)
        for col in stages:
            transform(row, col, active[col])
            if row['states'][col] in {'missing','not_applicable','not_measured'}:
                spec = active[col]
                if selector := spec.get('select_by'):
                    spec = merge_rule(spec, spec['by'][row['clean'][selector]])
                unit = spec.get('unit', {})
                if unit.get('normalize_absent'):
                    label = row['source_cells'][unit['column']].strip()
                    if label in unit.get('from', {}):
                        update_label(row, col, spec, unit['target'], unit['from'][label]['basis'])
        del row['_targets']
        for col in headers:
            if col in fields:
                continue
            raw_cell = row['clean'][col]
            if '\ufffd' in raw_cell:
                row['states'][col] = 'unresolved'
                after = '' if layout['decoded_with_replacements'] else raw_cell
                add_event(row, col, 'encoding_replacement', after, 'Decoded source cell, see the original byte snapshot', review=True)
        if labels := bound_labels(row, plan, headers):
            row['display_units'] = labels
        audit.append(row)
    groups = deduplicate(audit, plan.get('dedupe'), headers)
    output = []
    for row in audit:
        if row['disposition'] == 'kept':
            output.append(row['clean'])
            row['output_row'] = len(output)
    return audit, groups, output


def per_field(headers, audit, clean):
    audit = [item for item in audit if item['disposition'] != 'quarantined']
    retained = [item for item in audit if item['output_row'] is not None]
    counts = defaultdict(Counter)
    retained_counts = defaultdict(Counter)
    for item in audit:
        for event in item['events']:
            if event['field'] is not None:
                counts[event['field']][event['code']] += 1
                if item['output_row'] is not None:
                    retained_counts[event['field']][event['code']] += 1
    fields = {}
    for col in headers:
        blank = sum(row[col] == '' for row in clean)
        fields[col] = {'input_blank': sum(item['source_cells'][col] == '' for item in audit), 'output_blank': blank,
                       'output_nonblank': len(clean) - blank, 'output_blank_rate': {'numerator': blank, 'denominator': len(clean)},
                       'input_states_after_rules': dict(Counter(item['states'][col] for item in audit)),
                       'output_states': dict(Counter(item['states'][col] for item in retained)),
                       'events_all_rows': dict(counts[col]), 'events_retained_rows': dict(retained_counts[col]),
                       'source_numeric_zero': sum(col in item['source_numeric_zero'] for item in audit),
                       'output_numeric_zero': sum(col in item['numeric_zero'] for item in retained)}
    return fields


def check_totals(plan, audit, clean):
    """Read retained values from the delivery, grouped by metric and target unit."""
    decision = plan.get('dedupe', {})
    wanted = [c for c in decision.get('required', []) if plan['fields'][c]['type'] in NUMERIC]
    columns = plan.get('checks', wanted)
    by = plan.get('report_by', [])
    totals = {}
    with localcontext() as ctx:
        ctx.prec = 8192
        for row in audit:
            if row['disposition'] == 'quarantined':
                continue
            for col in columns:
                quantity = row['quantities'].get(col, {})
                metric, unit = quantity.get('metric'), quantity.get('target')
                group = tuple(row['clean'][k] for k in by)
                key = (col, metric, unit, group)
                acc = totals.setdefault(key, {'field': col, 'metric': metric, 'unit': unit,
                                         'group': dict(zip(by, group)), 'n': 0, 'zeros': 0, 'sum': None})
                if row['output_row'] is None or row['states'][col] != 'valid':
                    continue
                output = clean[row['output_row'] - 1]
                value = Decimal(output[col])
                if quantity.get('column'):
                    require(output[quantity['column']] == unit, f'Inconsistent output unit at row {row["row"]}')
                acc['n'] += 1
                acc['zeros'] += int(value == 0)
                acc['sum'] = (acc['sum'] or Decimal(0)) + value
    for item in totals.values():
        if item['sum'] is not None:
            item['sum'] = format(item['sum'], 'f')
    return list(totals.values())


def summarize(layout, audit, groups, clean, plan):
    fields = layout['fields']
    reasons = Counter(event['code'] for row in audit for event in row['events'] if event.get('review'))
    qc_per_row = [sum(event['code'] == 'out_of_range' for event in row['events']) for row in audit]
    quarantined = sum(row['disposition'] == 'quarantined' for row in audit)
    ineligible = sum(r['disposition'] == 'ineligible' for r in audit)
    held = sum(r['disposition'] == 'held_conflict' for r in audit)
    decoded = layout['decoded_with_replacements']
    quality = {'status': 'partial' if reasons or decoded or not audit else 'ok', 'input_rows': len(audit),
               'output_rows': len(clean), 'removed_rows': len(audit) - len(clean), 'duplicate_groups': len(groups),
               'conflict_groups': sum(group['conflict'] for group in groups), 'fields': per_field(fields, audit, clean),
               'review_counts': dict(reasons), 'empty_table': not audit, 'qc_flagged_cells': sum(qc_per_row),
               'quarantined_rows': quarantined, 'decode_recovery_used': decoded,
               'structured_input_rows': len(audit) - quarantined, 'removed_dedupe_rows': len(audit) - len(clean) - quarantined - ineligible - held,
               'ineligible_rows': ineligible, 'held_conflict_rows': held,
               'numeric_checks': check_totals(plan, audit, clean),
               'exclusion_counts': dict(Counter(row.get('exclusion', row['disposition']) for row in audit
                                                if row['output_row'] is None)),
               'pending_keys': [g['key'] for g in groups if g['conflict'] and len(g['survivors']) != 1],
               'removed_equivalent_rows': sum(row['disposition'] == 'removed_equivalent' for row in audit),
               'removed_conflict_rows': sum(row['disposition'] == 'removed_conflict' for row in audit),
               'review_rows': sum(any(ev.get('review') for ev in row['events']) for row in audit),
               'qc_flagged_retained_cells': sum(count for count, row in zip(qc_per_row, audit) if row['output_row'] is not None),
               'qc_censor_bound_flags': reasons['censor_bound_out_of_range'],
               'definitions': {'input_states_after_rules': 'Structured input rows after field rules and before deduplication',
                               'removed_rows': 'All rows outside cleaned.csv, see excluded.csv',
                               'output_states': 'Retained records only', 'duplicate_groups': 'All complete keys with multiple rows',
                               'blank_rates': 'Blank cells over actual cleaned rows. Denominator 0 means undefined.'}}
    quality['display_states'] = {
        col: dict(Counter(display_state(row, col) for row in audit if row['output_row'] is not None))
        for col, spec in plan.get('fields', {}).items() if spec['type'] in NUMERIC}
    if 'sources' in layout:
        counts = {file: {'input_rows': 0, 'output_rows': 0} for file in layout['sources']}
        for row in audit:
            record = counts[row['source']['file']]
            record['input_rows'] += 1
            record['output_rows'] += int(row['output_row'] is not None)
        quality['source_counts'] = counts
    if by := plan.get('report_by'):
        strata = defaultdict(list)
        for row in audit:
            if row['disposition'] == 'quarantined':
                continue
            strata[tuple(row['clean'][col] for col in by)].append(row)
        quality['strata'] = [{'key': dict(zip(by, values)), 'input_rows': len(members),
                              'output_rows': sum(row['output_row'] is not None for row in members),
                              'fields': per_field(fields, members, [clean[row['output_row'] - 1] for row in members
                                                                    if row['output_row'] is not None])}
                             for values, members in strata.items()]
    return quality


def report(q, groups, plan, audit):
    def safe(value):
        return str(value).replace('&', '&amp;').replace('\n', ' ').replace('\r', ' ').replace('|', r'\|').replace('<', '&lt;')

    lines = [
        '# 汇总表清洗记录',
        f"运行状态 {q['status']}。{q['input_rows']} 条输入减去 {q['quarantined_rows']} 条错列隔离、"
        f"{q['ineligible_rows']} 条不合格、{q['held_conflict_rows']} 条冲突待核、"
        f"{q['removed_equivalent_rows']} 条等价副本和 {q['removed_conflict_rows']} 条按规则淘汰的版本，"
        f"留用 {q['output_rows']} 条。共 {q['duplicate_groups']} 个重复键，其中 {q['conflict_groups']} 个存在冲突。",
        f"范围检查命中 {q['qc_flagged_cells']} 格，留用行中 {q['qc_flagged_retained_cells']} 格。"
        f"另有删失界限异常 {q['qc_censor_bound_flags']} 格。{q['review_rows']} 条源记录需要核查。",
        f"来源依据为 {safe(plan.get('source') or 'manifest.json 中的源文件及其指纹')}。",
        '', '## 字段质量', '',
        '输入空格按结构完整的原始行计。其余列均按留用行统计，空格分母为零时比例无定义。'
        '未测、删失、无效与待核是不同的处理状态，不能相加当作所有空格。范围检查包含按规则置空的值。',
        '', '| 字段 | 输入空格 | 输出空格/行数 | 零值 | 缺失 | 未测 | 不适用 | 删失 | 无效 | 待核 | 超界 | 换算 |',
        '|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|',
    ]
    for field, stat in q['fields'].items():
        events = stat['events_retained_rows']
        counts = [stat['output_states'].get(k, 0) for k in
                  ('missing', 'not_measured', 'not_applicable', 'censored', 'invalid', 'unresolved')]
        cells = [safe(field), stat['input_blank'], f"{stat['output_blank']}/{q['output_rows']}",
                 stat['output_numeric_zero'], *counts, events.get('out_of_range', 0), events.get('unit_conversion', 0)]
        lines.append('| ' + ' | '.join(map(str, cells)) + ' |')
    if q.get('source_counts'):
        lines += ['', '## 各原表的输入与留用', '', '| 文件 | 输入 | 留用 | 未留用 |', '|---|---:|---:|---:|']
        for name, item in list(q['source_counts'].items())[:20]:
            n, k = item['input_rows'], item['output_rows']
            lines.append(f'| {safe(name)} | {n} | {k} | {n-k} |')
    if q['display_states']:
        lines += ['', '按交付表状态复核，超界保留的数值在此单列为 flagged。']
        for field, counts in list(q['display_states'].items())[:20]:
            lines.append(f"- {safe(field)} " + '、'.join(f'{key} {value}' for key, value in counts.items()))
    if q['exclusion_counts']:
        lines += ['', '排除原因按源记录计，最多列出前 20 类。原值和定位见 excluded.csv。', '',
                  '| 原因 | 条数 |', '|---|---:|']
        lines.extend(f'| {safe(code)} | {n} |' for code, n in list(q['exclusion_counts'].items())[:20])
    if q['numeric_checks']:
        lines.extend(['', '## 留用数值复核', '', '分指标及目标单位从主表复算。校验和只用于对账，不代表总体量。'
                      '各组最多展示前 20 项，完整明细见 quality.json 的 numeric_checks。',
                      '', '| 字段 | 指标及分组 | 单位 | 有效数 | 真零 | 校验和 |', '|---|---|---|---:|---:|---:|'])
        for item in q['numeric_checks'][:20]:
            key = ', '.join(f'{k}={v}' for k, v in item['group'].items())
            if item['metric'] is not None and item['metric'] not in item['group'].values():
                key = (item['metric'] + ' ' + key).strip()
            cells = [item['field'], key, item['unit'] or '', item['n'], item['zeros'], item['sum'] or '无有效值']
            lines.append('| ' + ' | '.join(map(safe, cells)) + ' |')
    if q['pending_keys']:
        lines += ['', '待复核键（前 12 个） ' + safe(json.dumps(q['pending_keys'][:12], ensure_ascii=False))]
    if groups:
        lines.extend(['', '## 重复记录', '', '序号按输入记录计，物理行或 JSON 位置见 row_audit.jsonl。'
                      '此处最多列 12 组，全部成员、差异和处理依据见 duplicates.json。', ''])
        for group in groups[:12]:
            fields = ', '.join(map(safe, group['different_fields']))
            decision = f'冲突涉及 {fields}' if fields else '等价'
            if group['decision'] == 'best_valid' and not fields:
                decision = '最高有效等级无分歧' if group['survivors'] else '无合格记录'
            lines.append(f"- {group['id']} {safe(group['key'])} {decision}，{group['decision']}，"
                         f"从 {len(group['members'])} 条保留 {len(group['survivors'])} 条，"
                         f"留用序号 {group['survivors'][:12]}{'…' if len(group['survivors']) > 12 else ''}。")
    # Keep a few directly traceable examples. Per-record JSONL preserves the full evidence.
    labels = {'out_of_range': '超出范围', 'censored': '删失', 'unknown_unit': '单位未登记',
              'unit_conflict': '单位冲突', 'missing': '缺失', 'not_measured': '未测', 'not_applicable': '不适用',
              'invalid_number': '无法解析', 'unknown_metric': '未知指标', 'unusable_key': '主键不完整',
              'encoding_replacement': '编码错误', 'row_width_mismatch': '错列隔离', 'unit_conversion': '换算'}
    examples = {}
    for row in audit:
        for ev in row['events']:
            code, field = ev['code'], ev['field']
            if code in {'conflicting_key', 'excluded'} or (code not in labels and not ev.get('review')):
                continue
            quantity = row.get('quantities', {}).get(field, {})
            identity = (code, field, quantity.get('metric'))
            if identity in examples or len(examples) == 16:
                continue
            source = row['source']
            location = (source.get('file', '') + ' ' + source_position(source)).strip()
            raw = row['source_cells'].get(field, row['raw'])
            value = row['clean'].get(field, '') or '空'
            label = quantity.get('raw_unit') or ''
            if label and str(raw).strip().endswith(label.strip()):
                label = ''
            target = quantity.get('target', '') if value != '空' else ''
            if 'canonical_bound' in ev:
                value = f"空（界限 {ev['comparator']}{ev['canonical_bound']} {ev['target_unit']}）"
            if code == 'out_of_range':
                value += (f"（范围 {ev.get('minimum') if ev.get('minimum') is not None else '无下限'} 到 "
                         f"{ev.get('maximum') if ev.get('maximum') is not None else '无上限'}，{ev['action']}）")
            if row['disposition'] != 'kept':
                value += f"（未留用 {row['disposition']}）"
            cells = [location, field or '整行', labels.get(code, code), f'{str(raw)[:60]} {label}', f'{value} {target}']
            examples[identity] = '| ' + ' | '.join(safe(c).strip() for c in cells) + ' |'
    if examples:
        lines.extend(['', '## 代表性变更', '', '按字段、指标及原因展示首例，最多 16 项。行号指输入文件位置。',
                      '', '| 源位置 | 字段 | 原因 | 原始记录 | 结果 |', '|---|---|---|---|---|', *examples.values()])
    if q['review_counts']:
        lines.extend(['', '待核事件按条计，同一行可有多条。' + '、'.join(
            f'{code} × {count}' for code, count in q['review_counts'].items()) + '。'])
    lines.extend(['', '数值均来自原表或规则授权的转换，未填补，未从汇总数据估计总体。'
                  '交付表 main.csv，原列清洗表 cleaned.csv，未留用的原始记录与原因见 excluded.csv。'
                  '查看原表、规则和逐行变更时请对照 original.*、rules.json、row_audit.jsonl 与 quality.json。',
                  '复核时进入本目录，运行 python clean.py check --out . --replay。', ''])
    return '\n'.join(lines)


def output_table(path, columns, rows):
    with path.open('w', encoding='utf-8', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=columns, lineterminator='\r\n')
        writer.writeheader()
        writer.writerows(rows)


def excluded_table(layout, audit, groups):
    """Keep original labels and raw values. Prefix metadata on a real name collision."""
    source = layout['source_fields']
    columns = list(source)
    meta = {}
    extras = ('source_file', 'kept_source_file') if 'sources' in layout else ()
    for name in ('source_row', 'source_line', 'reason', 'kept_source_row', 'kept_source_line', 'unaligned_cells', *extras):
        col = name
        while col in columns:
            col = '_' + col
        columns.append(col)
        meta[name] = col
    index = {g['id']: g['survivors'] for g in groups}
    def location(loc):
        line = str(loc.get('line_start', loc.get('line', loc.get('pointer'))))
        if loc.get('line_end') != loc.get('line_start'):
            line += '-' + str(loc['line_end'])
        return line

    rows = []
    for row in audit:
        if row['output_row'] is not None:
            continue
        line = location(row['source'])
        raw = row['raw']
        ragged = isinstance(raw, list)
        original = row['source_cells'] if extras else raw
        cells = {k: '' if ragged else text(original[k]) for k in source}
        reason = row.get('exclusion') or ('row_width_mismatch' if ragged else row['disposition'])
        survivors = index.get(row['group'], [])
        winner = row.get('representative', survivors[0] if len(survivors) == 1 else None)
        if extras:
            cells[meta['source_file']] = row['source']['file']
            cells[meta['kept_source_file']] = audit[winner-1]['source']['file'] if winner else ''
        cells.update({meta['source_row']: str(row['row']), meta['source_line']: line,
                      meta['reason']: reason, meta['kept_source_row']: text(winner),
                      meta['kept_source_line']: location(audit[winner-1]['source']) if winner else '',
                      meta['unaligned_cells']: json.dumps(raw, ensure_ascii=False) if ragged else ''})
        rows.append(cells)
    return columns, rows


def display_state(row, field):
    state = row['states'][field]
    if state == 'valid' and any(e['field'] == field and e['code'] == 'out_of_range' for e in row['events']):
        return 'flagged'
    return state


def project(layout, audit, plan, filename):
    """Editable delivered table with state, calibrated bounds and provenance."""
    headers = layout['fields']
    selection = plan.get('view')
    if selection is None:
        selection = {c: c for c in headers}

        def append(key, term):
            while key in selection:
                key = '_' + key
            selection[key] = term

        for field, rule in plan.get('fields', {}).items():
            if rule['type'] in NUMERIC:
                for attr in ('state', 'op', 'bound', 'bound_unit'):
                    append(field + '_' + attr, '@' + field + '.' + attr)
        append('source_file', '@file')
        append('source_line', '@line')
    require(isinstance(selection, dict) and selection and all(key.strip() for key in selection),
            'view maps requested column names to existing values')
    metadata = {'@file', '@line', '@group', '@row', '@position'}
    attrs = {'state', 'op', 'bound', 'bound_unit', 'raw', 'raw_unit', 'qc'}
    for term in selection.values():
        name, _, attr = term.removeprefix('@').rpartition('.')
        require(term in headers or term in metadata or name in headers and attr in attrs,
                f'Unknown view field {term!r}')

    def lookup(term, row):
        if term in headers:
            return row.get('display_units', {}).get(term, row['clean'][term])
        if term in metadata:
            return {'@file': row['source'].get('file', filename), '@line': source_position(row['source']),
                    '@group': row['group'] or '', '@row': str(row['row']),
                    '@position': str(row['output_row'])}[term]
        col, _, attr = term.removeprefix('@').rpartition('.')
        events = [ev for ev in row['events'] if ev['field'] == col]
        censor = next((ev for ev in events if ev['code'] == 'censored'), {})
        qc = next((ev for ev in events if ev['code'] == 'out_of_range'), {})
        bound = censor.get('canonical_bound')
        if bound is None and not censor.get('review'):
            bound = censor.get('parsed_bound')
        return text({'state': display_state(row, col),
                     'op': censor.get('comparator'), 'bound': bound,
                     'bound_unit': censor.get('target_unit') if bound is not None else None,
                     'qc': qc.get('code'), 'raw': row['source_cells'][col],
                     'raw_unit': row['quantities'].get(col, {}).get('raw_unit')}[attr])

    return list(selection), [{key: lookup(term, row) for key, term in selection.items()}
                             for row in audit if row['output_row'] is not None]


def write_bundle(directory, blob, filename, plan_bytes, plan, layout, audit, groups, clean, assets):
    suffix = Path(filename).suffix
    snapshot = 'original' + (suffix if re.fullmatch(r'\.[A-Za-z0-9]{1,12}', suffix) else '.bin')
    (directory / snapshot).write_bytes(blob)
    for name, content in assets.items():
        (directory / name).write_bytes(content)
    if plan.get('catalog'):
        write_json(directory / 'resolved.json', plan)
    output_table(directory / 'main.csv', *project(layout, audit, plan, filename))
    (directory / 'rules.json').write_bytes(plan_bytes)
    output_table(directory / 'cleaned.csv', layout['fields'], clean)
    output_table(directory / 'excluded.csv', *excluded_table(layout, audit, groups))
    with (directory / 'row_audit.jsonl').open('w', encoding='utf-8', newline='\n') as log:
        for row in audit:
            log.write(json.dumps(row, ensure_ascii=False, allow_nan=False) + '\n')
    write_json(directory / 'duplicates.json', groups)
    quality = summarize(layout, audit, groups, clean, plan)
    write_json(directory / 'quality.json', quality)
    (directory / 'report.md').write_text(report(quality, groups, plan, audit), encoding='utf-8', newline='\n')
    (directory / 'clean.py').write_bytes(Path(__file__).read_bytes())
    write_json(directory / 'manifest.json', {'engine_version': VERSION, 'python': sys.version.split()[0],
               'engine_sha256': digest(Path(__file__).read_bytes()),
               'source_name': filename, 'source_reference': plan.get('source'), 'snapshot': snapshot,
               'input_layout': layout, 'schema': SCHEMA, 'assets': list(assets),
               'sha256': {p.name: digest(p.read_bytes()) for p in sorted(directory.iterdir())}})
    return quality


def verify(directory, replay):
    def load(filename):
        return read_json((directory / filename).read_text(encoding='utf-8-sig'))

    manifest = load('manifest.json')
    require(manifest.get('schema') == SCHEMA, 'Use the engine version listed in the manifest')
    snapshot = manifest['snapshot']
    require(re.fullmatch(r'original\.[A-Za-z0-9]{1,12}', snapshot) is not None, 'Invalid snapshot filename')
    names = {'rules.json', 'cleaned.csv', 'row_audit.jsonl', 'duplicates.json', 'quality.json',
             'report.md', 'clean.py', 'excluded.csv', 'main.csv', snapshot}
    assets = manifest['assets']
    require(isinstance(assets, list) and all(re.fullmatch(r'(?:table|dictionary)-[0-9]+\.[a-zA-Z0-9]{1,12}',n) for n in assets),
            'Invalid linked table snapshot')
    names.update(assets)
    if any(n.startswith('dictionary-') for n in assets):
        names.add('resolved.json')
    require(set(manifest['sha256']) == names, 'Incomplete manifest inventory')
    for name, sha in manifest['sha256'].items():
        require(not (directory / name).is_symlink(), f'Unexpected symbolic link: {name}')
        require(digest((directory / name).read_bytes()) == sha, f'Artifact hash mismatch: {name}')
    raw = (directory / snapshot).read_bytes()
    plan = load('rules.json')
    layout, source_rows, plan = read_inputs(raw, manifest['source_name'], plan,
                                            {n: (directory / n).read_bytes() for n in assets})
    if plan.get('catalog'):
        require(load('resolved.json') == plan, 'Dictionary and resolved conversions disagree')
    check_plan(plan, layout['fields'])
    require(layout == manifest['input_layout'], 'Reparsed input schema differs from the manifest')
    clean_layout, cleaned_rows = load_table((directory / 'cleaned.csv').read_bytes(), 'cleaned.csv', {})
    fields = layout['fields']
    require(clean_layout['fields'] == fields, 'Cleaned columns differ from declared output columns')
    clean = [row for _, row in cleaned_rows]
    with (directory / 'row_audit.jsonl').open(encoding='utf-8') as log:
        audit = [read_json(line) for line in log]
    require(len(audit) == len(source_rows), 'Every input record must be represented once in the audit')
    next_output = 0
    for index, ((source, row), entry) in enumerate(zip(source_rows, audit), 1):
        require(entry['row'] == index and entry['source'] == source and entry['raw'] == row, f'Raw audit mismatch at row {index}')
        if isinstance(row, list):
            require(entry['disposition'] == 'quarantined' and entry['output_row'] is None and entry['group'] is None and
                    [event['code'] for event in entry['events']] == ['row_width_mismatch'], f'Unlogged row quarantine at {index}')
            continue
        cells = source_cells(layout, source, row)
        require(cells == entry['source_cells'], f'Raw cell mapping differs at row {index}')
        for event in entry['events']:
            col = event['field']
            if col is None:
                continue
            require(event['before'] == cells[col], f'Broken change chain at row {index} field {col}')
            if event['code'] == 'unit_conversion' or 'canonical_bound' in event:
                original = Fraction(event.get('parsed_bound', event['before']))
                converted = Fraction(event.get('canonical_bound', event['after']))
                factor = Fraction(event['factor'])
                offset = Fraction(event['offset'])
                require(factor > 0 and (converted - offset) / factor == original,
                        f'Non-reversible unit conversion at row {index} field {col}')
            cells[col] = event['after']
        require(cells == entry['clean'], f'Unlogged cleanup at row {index}')
        require(entry.get('display_units', {}) == bound_labels(entry, plan, fields),
                f'Bound unit does not match the displayed limit at source row {index}')
        for col, state in entry['states'].items():
            if state in NULL_STATES - {'invalid', 'unresolved'}:
                require(cells[col] == '', f'Declared null state was filled at row {index} field {col}')
        if entry['disposition'] == 'kept':
            next_output += 1
            require(entry['output_row'] == next_output and next_output <= len(clean) and cells == clean[next_output - 1],
                    f'Cleaned record cannot be found at source row {index}')
        else:
            rejected = entry['disposition'] in {'ineligible', 'held_conflict'} and entry.get('exclusion')
            removed = entry['disposition'] in {'removed_conflict', 'removed_equivalent'} and entry['group'] is not None
            require((rejected or removed) and entry['output_row'] is None, f'Unaudited row removal at {index}')
    require(next_output == len(clean), 'Unexpected extra records in cleaned output')
    groups = load('duplicates.json')
    group_members = set()
    for group in groups:
        members = group['members']
        require(len(members) >= 2 and len(set(members)) == len(members) and group_members.isdisjoint(members),
                'A duplicate group repeats or overlaps source rows')
        require(all(type(idx) is int and 1 <= idx <= len(audit) for idx in members), 'Unknown duplicate member')
        group_members.update(members)
        require(all(audit[idx - 1]['group'] == group['id'] for idx in members), 'Duplicate groups disagree with row audit')
        actual = [idx for idx in members if audit[idx - 1]['output_row'] is not None]
        require((actual or group.get('decision') == 'best_valid') and actual == group['survivors'],
                'Duplicate survivor map disagrees with cleaned output')
    require(group_members == {item['row'] for item in audit if item['group'] is not None}, 'Unaccounted duplicate groups')
    columns, material = project(layout, audit, plan, manifest['source_name'])
    with (directory / 'main.csv').open(encoding='utf-8', newline='') as f:
        reader = csv.DictReader(f, strict=True)
        require(reader.fieldnames == columns and list(reader) == material,
                'Main table values, status, bounds or source positions disagree with the ledger')
    expected_header, expected_rows = excluded_table(layout, audit, groups)
    with (directory / 'excluded.csv').open('r', encoding='utf-8', newline='') as f:
        reader = csv.DictReader(f, strict=True)
        require(reader.fieldnames == expected_header and list(reader) == expected_rows
                and len(expected_rows) + len(clean) == len(source_rows),
                'Exclusions disagree with original record positions, values or decisions')
    quality = summarize(layout, audit, groups, clean, plan)
    require(quality == load('quality.json'), 'Quality report does not reconcile with cleaned table and audit')
    require(report(quality, groups, plan, audit) == (directory / 'report.md').read_text(encoding='utf-8'),
            'Readable report does not reconcile with the actual results')
    if replay:
        require(process(plan, layout, source_rows) == (audit, groups, clean), 'Snapshot and rules do not reproduce the artifacts')
    return quality


def source_input(data, plan):
    """Do not apply input-only sentinels or scaling to this tool's own output."""
    folder = data.parent
    marker = folder / 'manifest.json'
    if data.name in {'main.csv', 'cleaned.csv'} and marker.is_file():
        require(not marker.is_symlink(), 'Bundle manifest must be a regular file')
        manifest = read_json(marker.read_text(encoding='utf-8-sig'))
        if isinstance(manifest, dict) and str(manifest.get('schema', '')).startswith('research-clean/'):
            require(manifest['schema'] == SCHEMA and manifest.get('engine_version') == VERSION,
                    'Use the original source or the original engine for a different bundle version')
            verify(folder, replay=True)
            require(read_json((folder / 'rules.json').read_text(encoding='utf-8-sig')) == plan,
                    'Rules changed. Run the new rules on the original source, not on cleaned.csv.')
            return ((folder / manifest['snapshot']).read_bytes(), manifest['source_name'],
                    {name: (folder / name).read_bytes() for name in manifest['assets']})
    return data.read_bytes(), data.name, {}


def run_table(data, out, plan, dictionary=None):
    """Write and replay an immutable bundle. Plan may be a dict, JSON bytes or a path."""
    temp = None
    try:
        target = Path(out).absolute()
        require(not target.is_symlink(), 'Output directory must be new; preserve previous runs')
        if isinstance(plan, dict):
            plan_bytes = (json.dumps(plan, ensure_ascii=False, allow_nan=False, indent=2) + '\n').encode('utf-8')
        elif isinstance(plan, bytes):
            plan_bytes = plan
        else:
            plan_bytes = Path(plan).read_bytes()
        plan = read_json(plan_bytes.decode('utf-8-sig'))
        blob, filename, assets = read_sources(data, plan, dictionary)
        if target.exists():
            marker = target / 'manifest.json'
            require(marker.is_file() and not marker.is_symlink(), 'Output directory must be new; preserve previous runs')
            previous = read_json(marker.read_text(encoding='utf-8-sig'))
            old_hash = previous.get('sha256', {})
            require(previous.get('schema') == SCHEMA and previous.get('source_name') == filename
                    and previous.get('engine_sha256') == digest(Path(__file__).read_bytes())
                    and old_hash.get('rules.json') == digest(plan_bytes)
                    and old_hash.get(previous.get('snapshot')) == digest(blob),
                    'Output directory must be new for changed inputs, rules or engine')
            return verify(target, replay=True)
        layout, records, plan = read_inputs(blob, filename, plan, assets)
        audit, groups, clean = process(plan, layout, records)
        target.parent.mkdir(parents=True, exist_ok=True)
        temp = Path(tempfile.mkdtemp(prefix='.clean-stage-', dir=target.parent))
        quality = write_bundle(temp, blob, filename, plan_bytes, plan, layout, audit, groups, clean, assets)
        verify(temp, replay=True)
        require(not target.exists() and not target.is_symlink(), 'Output directory was created by another run')
        temp.rename(target)
        temp = None
        return quality
    finally:
        if temp is not None:
            shutil.rmtree(temp, ignore_errors=True)


def deliver(data, out, plan, *, case_id, dictionary=None, paths=None):
    """Write the common flat, path-valued result contract; retain the verified bundle."""
    root = Path(out).absolute()
    target, index = root / 'cleaning', root / 'result.json'
    require(isinstance(case_id, (str, int)) and type(case_id) is not bool and str(case_id).strip(),
            'Supply the actual case_id')
    require(not index.is_symlink() and not root.is_symlink(), 'Use a regular output directory')
    if paths is None:
        paths = {'table': 'main.csv', 'audit': 'row_audit.jsonl', 'report': 'report.md'}
    permitted = {'main.csv', 'row_audit.jsonl', 'report.md', 'cleaned.csv', 'quality.json', 'excluded.csv',
                 'duplicates.json', 'manifest.json', 'rules.json', 'clean.py'}
    require(isinstance(paths, dict) and paths and not {'case_id', 'status'} & paths.keys()
            and all(isinstance(k, str) and k.strip() and v in permitted for k, v in paths.items()),
            'Use paths only for named output files. Use run_table for nested result contracts.')
    if index.exists():
        require((target / 'manifest.json').is_file(), 'Preserve an unrelated result and choose a new output directory')
    quality = run_table(data, target, plan, dictionary=dictionary)
    result = {'case_id': case_id, 'status': quality['status'],
              **{k: 'cleaning/' + name for k, name in paths.items()}}
    for key in paths:
        require((root / result[key]).is_file(), f'Missing artifact for {key}')
    with (target / 'main.csv').open(encoding='utf-8', newline='') as stream:
        require(sum(1 for _ in csv.DictReader(stream, strict=True)) == quality['output_rows'],
                'Delivered row count changed after verification')
    if index.exists():
        require(read_json(index.read_text(encoding='utf-8-sig')) == result, 'Preserve existing result and choose a new output directory')
    else:
        with tempfile.TemporaryDirectory(prefix='.result-', dir=root) as staging:
            tmp = Path(staging) / 'result.json'
            write_json(tmp, result)
            require(read_json(tmp.read_text(encoding='utf-8')) == result, 'Cannot round-trip result.json')
            require(not index.exists() and not index.is_symlink(), 'Output appeared during validation')
            tmp.rename(index)
    return result


def cli():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    inspect = commands.add_parser('inspect', help='Read headers and source-positioned lexical samples')
    inspect.add_argument('--data', type=Path, required=True)
    inspect.add_argument('--input-options', type=Path, help='JSON object, either parser options or a plan with input')
    inspect.add_argument('--encoding')
    inspect.add_argument('--delimiter')
    inspect.add_argument('--limit', type=int, default=5)
    run = commands.add_parser('run', help='Clean compatible flat tables in order')
    run.add_argument('--data', type=Path, action='append', required=True, help='Repeat for each table')
    run.add_argument('--dictionary', type=Path, help='Supplied unit/QC table mapped in plan.catalog')
    run.add_argument('--plan', type=Path, required=True, help='UTF-8 JSON file or - for stdin')
    run.add_argument('--out', type=Path, required=True)
    check = commands.add_parser('check', help='Reconcile real artifacts, optionally replay the original and rules')
    check.add_argument('--out', type=Path, required=True)
    check.add_argument('--replay', action='store_true')
    args = parser.parse_args()
    try:
        if args.command == 'inspect':
            options = {} if not args.input_options else read_json(args.input_options.read_text(encoding='utf-8-sig'))
            options = options.get('input', options)
            if args.encoding:
                options['encoding'] = args.encoding
            if args.delimiter:
                options['delimiter'] = args.delimiter
            data = args.data.read_bytes()
            layout, rows = load_table(data, args.data.name, options)
            emit({'input_sha256': digest(data), 'rows': len(rows), 'layout': layout,
                  'sample': [{'source': loc, 'raw': row} for loc, row in rows[:max(0, args.limit)]]})
            return 0
        if args.command == 'check':
            quality = verify(args.out, args.replay)
            emit({'verified': True, 'replayed': args.replay, 'status': quality['status'],
                  'input_rows': quality['input_rows'], 'output_rows': quality['output_rows']})
            return 0
        quality = run_table(args.data, args.out, sys.stdin.buffer.read() if str(args.plan) == '-' else args.plan,
                            dictionary=args.dictionary)
        emit({key: quality[key] for key in ('status', 'input_rows', 'output_rows', 'removed_rows', 'duplicate_groups',
                                            'conflict_groups', 'removed_equivalent_rows', 'removed_conflict_rows',
                                            'ineligible_rows', 'held_conflict_rows',
                                            'qc_flagged_retained_cells', 'quarantined_rows', 'decode_recovery_used', 'review_counts', 'empty_table')})
        return 0
    except (ValueError, OSError, KeyError, LookupError, TypeError, AttributeError, InvalidOperation, csv.Error) as error:
        print(json.dumps({'status': 'failed', 'error': type(error).__name__, 'detail': str(error)}, ensure_ascii=True),
              file=sys.stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(cli())
