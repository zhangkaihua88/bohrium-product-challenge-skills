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


VERSION = '1.0.0'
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
             'formats', 'require_offset', 'assume_offset', 'utc', 'select_by', 'by'}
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


def check_plan(plan, headers):
    require(isinstance(plan, dict) and plan.get('version') == 1, 'Rule plan requires version 1')
    known = {'version', 'source', 'input', 'fields', 'dedupe', 'report_by'}
    require(set(plan) <= known, f'Unrecognized plan keys {sorted(set(plan) - known)}')
    fields = plan.get('fields', {})
    require(isinstance(fields, dict) and set(fields) <= set(headers), 'Field rules refer to absent columns')
    reserved = defaultdict(set)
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
        for entry in alternatives:
            if col := entry.get('unit', {}).get('column'):
                reserved[col].add(field)
    require(all(len(owners) == 1 and column not in fields for column, owners in reserved.items()),
            'A row-unit column must have exactly one owning numeric field and no independent field rule')
    require(all(spec.get('select_by') not in reserved for spec in fields.values()), 'A row-unit column cannot select metric rules')
    report_by = plan.get('report_by', [])
    require(isinstance(report_by, list) and set(report_by) <= set(headers), 'report_by contains unknown fields')
    if dedupe := plan.get('dedupe'):
        for name in ('key', 'compare'):
            values = dedupe.get(name, headers if name == 'compare' else [])
            require(isinstance(values, list) and len(set(values)) == len(values) and values and set(values) <= set(headers),
                    f'dedupe.{name} must list known unique fields')
        require(dedupe.get('keep') in {'first', 'last', 'all'} and bool(dedupe.get('basis')),
                'dedupe requires a keep decision and basis')
        conflict = dedupe.get('on_conflict', 'retain')
        require(conflict in {'retain', 'first', 'last', 'ranked'}, 'Invalid dedupe.on_conflict policy')
        if conflict != 'retain':
            require(bool(dedupe.get('conflict_basis')), 'Conflict removal needs explicit work-order evidence')
        if conflict == 'ranked':
            order = dedupe.get('rank', {})
            require(order.get('field') in headers and isinstance(order.get('order'), list) and order['order']
                    and len(set(order['order'])) == len(order['order']), 'ranked requires unique ordered field values')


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
    label = row['clean'][column].strip() if column else ''
    target = unit['target']
    candidates = {target: {'factor': '1', 'basis': spec['basis']}, **unit.get('from', {})}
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
    reported_unit = row['clean'].get(unit.get('column'), unit.get('default'))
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
        if metric not in base['by']:
            invalid(row, field, 'unknown_metric', spec, f'No field rule for {selector}={metric!r}')
            return
        spec = merge_rule(base, base['by'][metric])
    token = raw.strip()
    marker = token.casefold() if spec.get('missing_casefold') else token
    missing = spec.get('missing', {})
    if spec.get('missing_casefold'):
        missing = {key.casefold(): value for key, value in missing.items()}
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


def fingerprint(row, fields):
    values = []
    for field in fields:
        state = row['states'][field]
        value = row['clean'][field]
        if state == 'valid' and field in row['numeric_fields']:
            value = Decimal(value)
        elif state == 'censored':
            details = next(event for event in row['events'] if event['field'] == field and event['code'] == 'censored')
            bound = details.get('canonical_bound', details.get('parsed_bound'))
            value = (details.get('comparator'), Decimal(bound) if bound is not None else
                     details.get('reported_bound', details.get('raw_token')), details.get('target_unit', details.get('source_unit')))
        elif state in {'invalid', 'unresolved'}:
            # Two unusable cells do not become equivalent just because both were blanked.
            value = row['source_cells'][field]
        values.append((state, value))
    return tuple(values)


def deduplicate(audit, spec, fields):
    if not spec:
        return []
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
        if decision == 'first':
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
        for row in rows:
            row['group'] = group['id']
            add_event(row, None, codes, None, basis, group=group['id'], review=conflict and len(kept) > 1)
            if row['row'] not in survivors:
                row['disposition'] = 'removed_conflict' if conflict else 'removed_equivalent'
        result.append(group)
    return result


def process(plan, layout, records):
    headers = layout['fields']
    fields = plan.get('fields', {})
    check_plan(plan, headers)
    stages = sorted(fields, key=lambda col: fields[col]['type'] in NUMERIC)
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
        cells = {col: text(raw[origin]) for col, origin in zip(headers, layout['source_fields'])}
        row = {'row': index, 'source': locator, 'raw': raw, 'source_cells': cells, 'clean': cells.copy(),
               'states': {key: 'valid' if value != '' else 'missing' for key, value in cells.items()},
               'numeric_fields': [], 'source_numeric_zero': [], 'numeric_zero': [], 'events': [], 'disposition': 'kept',
               'output_row': None, 'group': None}
        for col in stages:
            transform(row, col, fields[col])
        for col in headers:
            if col in fields:
                continue
            raw_cell = row['clean'][col]
            if '\ufffd' in raw_cell:
                row['states'][col] = 'unresolved'
                after = '' if layout['decoded_with_replacements'] else raw_cell
                add_event(row, col, 'encoding_replacement', after, 'Decoded source cell, see the original byte snapshot', review=True)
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


def summarize(layout, audit, groups, clean, plan):
    fields = layout['fields']
    reasons = Counter(event['code'] for row in audit for event in row['events'] if event.get('review'))
    qc_per_row = [sum(event['code'] == 'out_of_range' for event in row['events']) for row in audit]
    quarantined = sum(row['disposition'] == 'quarantined' for row in audit)
    decoded = layout['decoded_with_replacements']
    quality = {'status': 'partial' if reasons or decoded or not audit else 'ok', 'input_rows': len(audit),
               'output_rows': len(clean), 'removed_rows': len(audit) - len(clean), 'duplicate_groups': len(groups),
               'conflict_groups': sum(group['conflict'] for group in groups), 'fields': per_field(fields, audit, clean),
               'review_counts': dict(reasons), 'empty_table': not audit, 'qc_flagged_cells': sum(qc_per_row),
               'quarantined_rows': quarantined, 'decode_recovery_used': decoded,
               'structured_input_rows': len(audit) - quarantined, 'removed_dedupe_rows': len(audit) - len(clean) - quarantined,
               'qc_flagged_retained_cells': sum(count for count, row in zip(qc_per_row, audit) if row['output_row'] is not None),
               'qc_censor_bound_flags': reasons['censor_bound_out_of_range'],
               'definitions': {'input_states_after_rules': 'Structured input rows after field rules and before deduplication',
                               'removed_rows': 'Quarantined source records plus removed duplicate or resolved conflict records',
                               'output_states': 'Retained records only', 'duplicate_groups': 'All complete keys with multiple rows',
                               'blank_rates': 'Blank cells over actual cleaned rows. Denominator 0 means undefined.'}}
    if by := plan.get('report_by'):
        strata = defaultdict(list)
        for row in audit:
            if row['disposition'] == 'quarantined':
                continue
            strata[tuple(row['clean'][col] for col in by)].append(row)
        quality['strata'] = [{'key': dict(zip(by, values)), 'input_rows': len(members),
                              'fields': per_field(fields, members, [clean[row['output_row'] - 1] for row in members
                                                                    if row['output_row'] is not None])}
                             for values, members in strata.items()]
    return quality


def output_table(path, columns, rows):
    with path.open('w', encoding='utf-8', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=columns, lineterminator='\r\n')
        writer.writeheader()
        writer.writerows(rows)


def write_bundle(directory, blob, filename, plan_bytes, plan, layout, audit, groups, clean):
    suffix = Path(filename).suffix
    snapshot = 'original' + (suffix if re.fullmatch(r'\.[A-Za-z0-9]{1,12}', suffix) else '.bin')
    (directory / snapshot).write_bytes(blob)
    (directory / 'rules.json').write_bytes(plan_bytes)
    output_table(directory / 'cleaned.csv', layout['fields'], clean)
    with (directory / 'row_audit.jsonl').open('w', encoding='utf-8', newline='\n') as log:
        for row in audit:
            log.write(json.dumps(row, ensure_ascii=False, allow_nan=False) + '\n')
    write_json(directory / 'duplicates.json', groups)
    quality = summarize(layout, audit, groups, clean, plan)
    write_json(directory / 'quality.json', quality)
    write_json(directory / 'manifest.json', {'engine_version': VERSION, 'python': sys.version.split()[0],
               'engine_sha256': digest(Path(__file__).read_bytes()),
               'source_name': filename, 'source_reference': plan.get('source'), 'snapshot': snapshot,
               'input_layout': layout, 'schema': 'research-clean/bundle-v1',
               'sha256': {p.name: digest(p.read_bytes()) for p in sorted(directory.iterdir())}})
    return quality


def verify(directory, replay):
    def load(filename):
        return read_json((directory / filename).read_text(encoding='utf-8-sig'))

    manifest = load('manifest.json')
    require(manifest.get('schema') == 'research-clean/bundle-v1', 'Unknown manifest schema')
    snapshot = manifest['snapshot']
    require(re.fullmatch(r'original\.[A-Za-z0-9]{1,12}', snapshot) is not None, 'Invalid snapshot filename')
    names = {'rules.json', 'cleaned.csv', 'row_audit.jsonl', 'duplicates.json', 'quality.json', snapshot}
    require(set(manifest['sha256']) == names, 'Incomplete manifest inventory')
    for name, sha in manifest['sha256'].items():
        require(digest((directory / name).read_bytes()) == sha, f'Artifact hash mismatch: {name}')
    raw = (directory / snapshot).read_bytes()
    plan = load('rules.json')
    layout, source_rows = load_table(raw, manifest['source_name'], plan.get('input', {}))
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
        cells = {field: text(row[origin]) for field, origin in zip(fields, layout['source_fields'])}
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
        for col, state in entry['states'].items():
            if state in NULL_STATES - {'invalid', 'unresolved'}:
                require(cells[col] == '', f'Declared null state was filled at row {index} field {col}')
        if entry['disposition'] == 'kept':
            next_output += 1
            require(entry['output_row'] == next_output and next_output <= len(clean) and cells == clean[next_output - 1],
                    f'Cleaned record cannot be found at source row {index}')
        else:
            require(entry['disposition'] in {'removed_conflict', 'removed_equivalent'} and entry['output_row'] is None and
                    entry['group'] is not None, f'Unaudited row removal at {index}')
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
        require(actual and actual == group['survivors'], 'Duplicate survivor map disagrees with cleaned output')
    require(group_members == {item['row'] for item in audit if item['group'] is not None}, 'Unaccounted duplicate groups')
    quality = summarize(layout, audit, groups, clean, plan)
    require(quality == load('quality.json'), 'Quality report does not reconcile with cleaned table and audit')
    if replay:
        require(process(plan, layout, source_rows) == (audit, groups, clean), 'Snapshot and rules do not reproduce the artifacts')
    return quality


def cli():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    inspect = commands.add_parser('inspect', help='Read headers and source-positioned lexical samples')
    inspect.add_argument('--data', type=Path, required=True)
    inspect.add_argument('--input-options', type=Path, help='JSON object, either parser options or a plan with input')
    inspect.add_argument('--encoding')
    inspect.add_argument('--delimiter')
    inspect.add_argument('--limit', type=int, default=5)
    run = commands.add_parser('run', help='Clean one flat table into a fresh immutable bundle')
    run.add_argument('--data', type=Path, required=True)
    run.add_argument('--plan', type=Path, required=True)
    run.add_argument('--out', type=Path, required=True)
    check = commands.add_parser('check', help='Reconcile real artifacts, optionally replay the original and rules')
    check.add_argument('--out', type=Path, required=True)
    check.add_argument('--replay', action='store_true')
    args = parser.parse_args()
    temp = None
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
        target = args.out.absolute()
        require(not target.exists() and not target.is_symlink(), 'Output directory must be new; preserve previous runs')
        blob = args.data.read_bytes()
        plan_bytes = args.plan.read_bytes()
        plan = read_json(plan_bytes.decode('utf-8-sig'))
        layout, records = load_table(blob, args.data.name, plan.get('input', {}))
        audit, groups, clean = process(plan, layout, records)
        target.parent.mkdir(parents=True, exist_ok=True)
        temp = Path(tempfile.mkdtemp(prefix='.clean-stage-', dir=target.parent))
        quality = write_bundle(temp, blob, args.data.name, plan_bytes, plan, layout, audit, groups, clean)
        verify(temp, replay=False)
        require(not target.exists() and not target.is_symlink(), 'Output directory was created by another run')
        temp.rename(target)
        temp = None
        emit({key: quality[key] for key in ('status', 'input_rows', 'output_rows', 'removed_rows', 'duplicate_groups',
                                            'conflict_groups', 'quarantined_rows', 'decode_recovery_used', 'review_counts', 'empty_table')})
        return 0
    except (ValueError, OSError, KeyError, LookupError, TypeError, AttributeError, InvalidOperation, csv.Error) as error:
        print(json.dumps({'status': 'failed', 'error': type(error).__name__, 'detail': str(error)}, ensure_ascii=True),
              file=sys.stderr)
        return 2
    finally:
        if temp is not None:
            shutil.rmtree(temp, ignore_errors=True)


if __name__ == '__main__':
    raise SystemExit(cli())
