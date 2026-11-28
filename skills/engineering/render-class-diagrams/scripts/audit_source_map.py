#!/usr/bin/env python3
"""Verify symbolic Java mappings against actual JVM class/method descriptors using javap."""
import argparse
import json
from pathlib import Path
import re
import shutil
import subprocess


def parameter_types(descriptor):
    rest = descriptor[1:descriptor.index(')')]
    primitives = dict(zip('BCDFIJSZ', ['byte', 'char', 'double', 'float', 'int', 'long', 'short', 'boolean']))
    result = []
    while rest:
        suffix = ''
        while rest.startswith('['):
            suffix += '[]'
            rest = rest[1:]
        if rest.startswith('L'):
            end = rest.index(';')
            value, rest = rest[1:end].replace('/', '.').replace('$', '.'), rest[end + 1:]
        else:
            value, rest = primitives[rest[0]], rest[1:]
        result.append(value + suffix)
    return result


def declarations(text):
    classes, methods = set(), set()
    owner, method = None, None
    for line in text.splitlines():
        match = re.search(r'(?:class|interface) ([\w.$]+)', line)
        if match and not line.startswith(' '):
            owner = match[1].replace('$', '.')
            classes.add(owner)
        if '(' in line and not line.strip().startswith('descriptor:'):
            match = re.search(r'([\w$]+)\(', line)
            method = match[1] if match else None
        if 'descriptor: (' in line and owner and method:
            methods.add((owner, method, tuple(parameter_types(line.split('descriptor: ', 1)[1]))))
    return classes, methods


def audit(mapping, classpath, javap):
    return audit_maps([(None, mapping)], classpath, javap)


def audit_maps(mappings, classpath, javap):
    targets = []
    for source, mapping in mappings:
        if not isinstance(mapping, dict):
            raise ValueError(f'{source or "Source map"}: expected a JSON object.')
        if isinstance(mapping.get('diagrams'), list):
            mapping = mapping.get('symbols', {})
        if not isinstance(mapping, dict):
            raise ValueError(f'{source or "Source map"}: expected a symbols object.')
        for name, entry in mapping.items():
            targets.append((source, name, entry, False))
            for label, value in entry.get('methods', {}).items():
                targets.append((source, name + '.' + label, {'className': entry['className'], **value}, True))
    names = sorted({target['className'] for _, _, target, _ in targets})
    # javap accepts binary names for nested classes. Discover them incrementally by replacing
    # rightmost type separators; package separators remain untouched until a real class is found.
    pending = names
    classes, methods = set(), set()
    for _ in range(8):
        if not pending:
            break
        command = [javap, '-s', '-p'] + (['-classpath', classpath] if classpath else []) + pending
        run = subprocess.run(command, text=True, capture_output=True, timeout=120)
        found, signatures = declarations(run.stdout)
        classes.update(found)
        methods.update(signatures)
        next_names = []
        for binary in pending:
            if binary.replace('$', '.') in classes:
                continue
            if '.' in binary:
                prefix, leaf = binary.rsplit('.', 1)
                next_names.append(prefix + '$' + leaf)
        pending = next_names
    result = []
    for source, label, target, is_method in targets:
        normalized = {**target, 'className': target['className'].replace('$', '.')}
        valid = normalized['className'] in classes
        if is_method:
            valid = valid and (normalized['className'], normalized['methodName'],
                tuple(value.replace('$', '.').replace('...', '[]') for value in normalized['parameterTypes'])) in methods
        row = {'label': label, 'target': normalized, 'status': 'verified' if valid else 'missing'}
        if source is not None:
            row['sourceMap'] = source
        result.append(row)
    return {'verification': 'JVM declarations only; does not establish IDEA indexing or actual navigation',
            'total': len(result), 'verified': sum(row['status'] == 'verified' for row in result), 'results': result}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source_maps', type=Path, nargs='+',
                        help='Class or sequence map JSON files for the same JVM classpath')
    parser.add_argument('--classpath-file', type=Path, help='UTF-8 file containing the platform-separated dependency classpath')
    parser.add_argument('--javap', default=shutil.which('javap'), help='Path to a compatible JDK javap executable')
    parser.add_argument('--report', type=Path, required=True)
    args = parser.parse_args()
    if not args.javap:
        parser.error('javap is unavailable; supply --javap')
    try:
        mappings = [(str(path) if len(args.source_maps) > 1 else None, json.loads(path.read_text(encoding='utf-8')))
                    for path in args.source_maps]
        classpath = args.classpath_file.read_text(encoding='utf-8').strip() if args.classpath_file else ''
        report = audit_maps(mappings, classpath, args.javap)
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    except (KeyError, ValueError, OSError, subprocess.TimeoutExpired) as error:
        parser.exit(1, str(error) + '\n')
    print(f"Verified {report['verified']}/{report['total']} JVM declarations; report: {args.report}")
    if report['verified'] != report['total']:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
