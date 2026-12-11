#!/usr/bin/env python3
"""Read the original case contract and check result fields and actual artifact paths."""
import argparse
from decimal import Decimal
import json
from pathlib import Path
import sys

from clean import require, unique_pairs


TYPES = {
    'object': (dict,), 'array': (list,), 'string': (str,), 'boolean': (bool,),
    'number': (int, Decimal), 'integer': (int,), 'null': (type(None),),
}
COMBINATORS = ('allOf', 'anyOf', 'oneOf')


def load(path):
    def invalid(token):
        raise ValueError(f'Non-finite number {token}')

    return json.loads(path.read_text(encoding='utf-8-sig'), object_pairs_hook=unique_pairs,
                      parse_float=Decimal, parse_constant=invalid)


def ref_target(root, reference):
    require(isinstance(reference, str) and reference.startswith('#/'),
            'Use the original contract directly for an external or unsupported schema reference')
    target = root
    try:
        for piece in reference[2:].split('/'):
            target = target[piece.replace('~1', '/').replace('~0', '~')]
    except (KeyError, TypeError) as error:
        raise ValueError(f'Unresolved local schema reference {reference!r}') from error
    require(isinstance(target, dict), f'Schema reference {reference!r} must point to an object')
    return target


def declared(contract, root=None, visited=()):
    if isinstance(contract, list):
        result = {}
        for item in contract:
            if isinstance(item, str):
                result[item] = {}
            elif isinstance(item, dict) and isinstance(item.get('name'), str):
                result[item['name']] = item
            else:
                raise ValueError('The contract list is prose or has an unknown shape. Read the original case directly.')
        return result, list(result)
    require(isinstance(contract, dict), 'The case did not supply a machine-readable output_contract')
    root = contract if root is None else root
    properties = contract.get('properties')
    required = contract.get('required')
    if '$ref' in contract or any(key in contract for key in COMBINATORS):
        props = dict(properties or {})
        keys = list(required or [])
        if '$ref' in contract:
            ref = contract['$ref']
            require(ref not in visited, 'Circular schema reference in output contract')
            ref_props, ref_required = declared(ref_target(root, ref), root, (*visited, ref))
            props.update(ref_props)
            keys.extend(ref_required)
        for key in COMBINATORS:
            if key not in contract:
                continue
            branches = [declared(branch, root, visited) for branch in contract[key]]
            require(branches, f'Empty {key} in output contract')
            for branch_props, _ in branches:
                props.update(branch_props)
            if key == 'allOf':
                keys.extend(field for _, branch_keys in branches for field in branch_keys)
            else:
                keys.extend(field for field in branches[0][1] if all(field in branch_keys for _, branch_keys in branches))
        return props, list(dict.fromkeys(keys))
    if isinstance(properties, dict):
        return properties, required if isinstance(required, list) else list(properties)
    fields = contract.get('fields')
    if isinstance(fields, (dict, list)):
        props, required = declared(fields)
        return props, contract.get('required', required)
    if isinstance(required, list):
        return declared(required)
    if contract.get('type') == 'object' or any(key in contract for key in ('$schema', '$defs', 'definitions')):
        return {}, []
    return contract, list(contract)


def check_schema(value, spec, where, root, seen=()):
    if isinstance(spec, str):
        words = spec.strip().lower()
        if words.startswith(('array of ', 'list of ', 'an array of ', 'a list of ')):
            spec = {'type': 'array'}
        elif words.startswith(('object with ', 'dictionary of ', 'an object with ')):
            spec = {'type': 'object'}
        elif words.startswith(('relative path to ', 'absolute path to ', 'path to ')):
            spec = {'type': 'string'}
    if not isinstance(spec, dict):
        return
    if '$ref' in spec:
        ref = spec['$ref']
        require((ref, where) not in seen, f'Circular schema reference at {where}')
        check_schema(value, ref_target(root, ref), where, root, (*seen, (ref, where)))
    for key in COMBINATORS:
        if key not in spec:
            continue
        matched = 0
        for branch in spec[key]:
            try:
                check_schema(value, branch, where, root, seen)
                matched += 1
            except ValueError:
                if key == 'allOf':
                    raise
        require(matched > 0 and (key != 'oneOf' or matched == 1), f'{where} fails {key} constraints')
    types = spec.get('type', [])
    types = [types] if isinstance(types, str) else types
    if types and all(kind in TYPES for kind in types):
        integral_decimal = isinstance(value, Decimal) and value == value.to_integral_value()
        require(any(type(value) in TYPES[kind] or kind == 'integer' and integral_decimal for kind in types),
                f'{where} has incorrect type, expected {types}')
    if isinstance(spec.get('enum'), list):
        require(any(value == option and isinstance(value, bool) == isinstance(option, bool) for option in spec['enum']),
                f'{where} has a value outside the declared enum')
    if 'const' in spec:
        require(value == spec['const'] and isinstance(value, bool) == isinstance(spec['const'], bool), f'{where} differs from const')
    if isinstance(value, dict) and ('properties' in spec or 'required' in spec):
        props = spec.get('properties', {})
        for key in spec.get('required', []):
            require(key in value, f'{where}/{key} is missing')
        if spec.get('additionalProperties') is False and isinstance(props, dict):
            extras = {'case_id'} if where == 'result' else set()
            require(set(value) <= (set(props) | extras), f'{where} has undeclared keys')
        for key in value.keys() & props.keys():
            check_schema(value[key], props[key], f'{where}/{key}', root, seen)
    if isinstance(value, list) and isinstance(spec.get('items'), dict):
        for index, item in enumerate(value):
            check_schema(item, spec['items'], f'{where}/{index}', root, seen)


def artifact(root, result, field):
    value = result
    for piece in field.removeprefix('/').split('/'):
        key = piece.replace('~1', '/').replace('~0', '~')
        value = value[int(key)] if isinstance(value, list) else value[key]
    require(isinstance(value, str) and value, f'{field} must contain a file path')
    path = Path(value)
    resolved = (root / path).resolve()
    require(resolved.is_relative_to(root.resolve()) and resolved.is_file(), f'{field} does not point to a file inside output')
    return resolved.relative_to(root.resolve()).as_posix()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=('show', 'check'))
    parser.add_argument('--case', type=Path, required=True)
    parser.add_argument('--result', type=Path)
    parser.add_argument('--artifact', action='append', default=[], help='A field name or JSON pointer containing an artifact path')
    args = parser.parse_args()
    try:
        case = load(args.case)
        case_id = case['case_id']
        require(type(case_id) is int or isinstance(case_id, str) and bool(case_id.strip()),
                'case_id must be the actual case identifier')
        contract = case['output_contract']
        props, required = declared(contract)
        require(isinstance(required, list) and all(isinstance(key, str) for key in required), 'Unknown required-field format')
        if args.command == 'show':
            print(json.dumps({'case_id': case_id, 'required': required, 'declared': props},
                             ensure_ascii=True, default=str, indent=2))
            return 0
        require(args.result is not None, '--result is required for check')
        result = load(args.result)
        require(isinstance(result, dict) and type(result.get('case_id')) is type(case_id) and result.get('case_id') == case_id,
                'Result case_id differs from the actual case')
        missing = set(required) - set(result)
        require(not missing, f'Missing case contract fields: {sorted(missing)}')
        if isinstance(contract, dict) and any(key in contract for key in ('properties', '$ref', *COMBINATORS)):
            check_schema(result, contract, 'result', contract)
        else:
            for key in props.keys() & result.keys():
                check_schema(result[key], props[key], f'result/{key}', contract)
        paths = {key: artifact(args.result.parent, result, key) for key in args.artifact}
        print(json.dumps({'case_id': case_id, 'required_fields_present': required,
                          'artifact_paths_verified': paths}, ensure_ascii=True, indent=2))
        return 0
    except (OSError, ValueError, KeyError, TypeError, IndexError, AttributeError) as error:
        print(json.dumps({'verified': False, 'detail': str(error)}, ensure_ascii=True), file=sys.stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
