#!/usr/bin/env python3
"""Render fenced Mermaid flowcharts into a portable offline viewer."""
import argparse
import html
import json
from pathlib import Path
import re
import shutil
from tempfile import TemporaryDirectory
from urllib.parse import quote

SKILL_ROOT = Path(__file__).resolve().parents[1]
ASSETS = SKILL_ROOT / 'assets'
MERMAID = 'mermaid-12.3.0.min.js'
SHARED_FILES = (MERMAID, 'mermaid-LICENSE')
RUNTIME_FILES = ('diagram-navigation.js', 'flowchart-edges.js', 'source-navigation-hint.js')


# Skip quoted labels (including multiline Markdown strings) and Mermaid comments.
# Only flag the known invalid combination of stadium and parallelogram delimiters.
FLOW_TOKENS = re.compile(
    r'^[ \t]*(?P<prefix>%{1,2})[ \t]+source-map:[ \t]*(?P<mapping>[^\n]*)'
    r'|%%[^\n]*|"[^"]*"'
    r'|(?<![\w-])(?P<node>[\w-]+)\(\[/"[^"\n]*"/\]\)',
    re.M,
)


def read_flowcharts(markdown):
    diagrams, first_lines = [], []
    heading = None
    position, line = 0, 1
    for match in re.finditer(r'^```mermaid[^\S\n]*\n(.*?)\n```[ \t]*$', markdown, re.M | re.S):
        if not re.match(r'\s*(?:flowchart|graph)\s+(?:TB|TD|BT|RL|LR)\b', match[1]):
            continue
        headings = re.findall(r'^#{1,6}[ \t]+(.+?)\s*$', markdown[position:match.start()], re.M)
        if headings:
            heading = headings[-1]
        line += markdown.count('\n', position, match.start(1))
        position = match.start(1)
        first_lines.append(line)
        diagrams.append({'title': heading or f'流程图 {len(diagrams) + 1}', 'source': match[1]})
    if not diagrams:
        raise ValueError('No fenced Mermaid flowchart/graph blocks with a direction found.')
    return diagrams, first_lines


def extract_diagrams(markdown):
    diagrams, _ = read_flowcharts(markdown)
    return diagrams


def source_target_error(node_id, target):
    if not node_id or not isinstance(target, dict) or set(target) != {'className', 'line'}:
        return f'{node_id!r} needs className and line'
    class_name, line = target['className'], target['line']
    if (not isinstance(class_name, str) or len(class_name) > 500
            or not all(part.replace('$', '_').isidentifier() for part in class_name.split('.'))):
        return f'invalid className for {node_id!r}'
    if type(line) is not int or not 1 <= line <= 2147483647:
        return f'line for {node_id!r} must be a positive 32-bit integer'
    return None


def extract_source_map(diagrams, require_source_links=False, first_lines=None):
    source_map, errors = {}, []
    for index, diagram in enumerate(diagrams, start=1):
        source = diagram['source']
        location = f"diagram {index} ({diagram['title']})"
        first_line = first_lines[index - 1] if first_lines is not None else 1
        line, position = first_line, 0
        has_directive = False
        # Strip comments and quoted labels before checking that an ID occurs
        # in the graph. The browser check confirms the exact rendered nodes.
        graph_text = FLOW_TOKENS.sub(
            lambda token: ' ' if token['node'] is None else token[0], source)
        graph_words = set(re.findall(r'[\w$]+(?:-[\w$]+)*', graph_text))
        for token in FLOW_TOKENS.finditer(source):
            if token['prefix'] is None and token['node'] is None:
                continue
            line += source.count('\n', position, token.start())
            position = token.start()
            if token['node'] is not None:
                node = token['node']
                errors.append(f'{location}, line {line}: mixed node shapes. Use {node}[/"label"/] '
                              f'for input/output or {node}(["label"]) for a terminator')
                continue
            context = f'source-map in {location}, line {line}'
            if has_directive:
                errors.append(f'{context}: expected one directive per diagram')
            has_directive = True
            if token['prefix'] == '%':
                errors.append(f'{context}: use %% source-map: with two percent signs')
                continue
            try:
                entries = json.loads(token['mapping'])
            except json.JSONDecodeError as error:
                errors.append(f'{context}: invalid JSON at payload column {error.colno}: {error.msg}')
                continue
            if not isinstance(entries, dict):
                errors.append(f'{context}: expected an object keyed by Mermaid node ID')
                continue
            if require_source_links and not entries:
                errors.append(f'{context}: provide at least one source link')
            for node_id, target in entries.items():
                issue = source_target_error(node_id, target)
                if issue:
                    errors.append(f'{context}: {issue}')
                elif node_id not in graph_words:
                    errors.append(f'{context}: unknown graph node {node_id!r}')
                else:
                    source_map[f'{index}:{node_id}'] = target
        if require_source_links and not has_directive:
            errors.append(f'source-map in {location}, line {first_line}: add a source-map directive for code flowcharts')
    if errors:
        raise ValueError('\n'.join(errors))
    return source_map


def publish(output, resource_dir, staged_output, staged_resources, overwrite):
    # HTML files are siblings even when different skills generate them.
    lock = output.parent / f'.{output.stem}.assets.lock'
    try:
        lock.mkdir()
    except FileExistsError as error:
        raise ValueError(f'Another generation is using {output}; retry after it finishes.') from error
    previous = lock / 'previous'
    try:
        if resource_dir.is_symlink() or (resource_dir.exists() and not resource_dir.is_dir()):
            raise ValueError(f'Expected a regular generated resources directory: {resource_dir}')
        if not overwrite and (output.exists() or resource_dir.exists()):
            raise ValueError(f'Output or resources already exist: {output}; use --overwrite.')
        if resource_dir.exists():
            resource_dir.rename(previous)
        installed = False
        try:
            staged_resources.rename(resource_dir)
            installed = True
            staged_output.replace(output)
        except BaseException:
            if installed:
                resource_dir.rename(staged_resources)
            if previous.exists():
                previous.rename(resource_dir)
            raise
        if previous.exists():
            shutil.rmtree(previous)
    finally:
        # Preserve the backup if a filesystem failure also prevented rollback.
        if not previous.exists():
            lock.rmdir()


def generate(source, output, title=None, overwrite=False, require_source_links=False):
    source, output = Path(source).resolve(), Path(output).resolve()
    module_dir = output.parent / 'assets' / 'viewers'
    resources = module_dir / output.stem
    if output == source or output.is_relative_to(SKILL_ROOT) or output.suffix.lower() != '.html':
        raise ValueError('Use an .html output outside the skill directory, distinct from the source.')
    if source.is_relative_to(resources.resolve()):
        raise ValueError('Markdown input must be outside the generated resources directory.')
    if not overwrite and (output.exists() or resources.exists()):
        raise ValueError('Output or resources already exist; use --overwrite.')
    for name in ('viewer.html',) + RUNTIME_FILES + SHARED_FILES:
        if not (ASSETS / name).is_file():
            raise ValueError(f'Skill package is incomplete: missing assets/{name}')
    shared = output.parent / 'assets' / 'shared' / MERMAID.removesuffix('.min.js')
    mermaid_url = quote((shared / MERMAID).relative_to(output.parent).as_posix(), safe='/')
    markdown = source.read_text(encoding='utf-8')
    diagrams, first_lines = read_flowcharts(markdown)
    source_map = extract_source_map(diagrams, require_source_links, first_lines)
    heading = re.search(r'^#[ \t]+(.+?)\s*$', markdown, re.M)
    title = title or (heading[1] if heading else source.stem)
    content = (ASSETS / 'viewer.html').read_text(encoding='utf-8')
    replacements = {
        '@@MERMAID@@': mermaid_url,
        '@@TITLE@@': html.escape(title),
        '@@ASSETS@@': html.escape(quote(resources.relative_to(output.parent).as_posix(), safe='/'), quote=True),
        '@@DIAGRAMS@@': json.dumps(diagrams, ensure_ascii=False).replace('<', '\\u003c'),
        '@@SOURCE_MAP@@': json.dumps(source_map, ensure_ascii=False).replace('<', '\\u003c'),
    }
    # One substitution pass prevents user text from being treated as template tokens.
    content = re.sub(r'@@(?:TITLE|ASSETS|MERMAID|DIAGRAMS|SOURCE_MAP)@@', lambda m: replacements[m[0]], content)
    module_dir.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix='.render-', dir=module_dir) as directory:
        staged_output = Path(directory) / 'page.html'
        staged_resources = Path(directory) / 'resources'
        staged_resources.mkdir()
        for name in RUNTIME_FILES:
            shutil.copyfile(ASSETS / name, staged_resources / name)
        staged_output.write_text(content, encoding='utf-8')
        shared.mkdir(parents=True, exist_ok=True)
        for name in SHARED_FILES:
            bundled, installed = ASSETS / name, shared / name
            if installed.is_symlink():
                raise ValueError(f'Expected a regular shared asset: {installed}')
            if installed.exists():
                if bundled.read_bytes() != installed.read_bytes():
                    raise ValueError(f'Shared asset differs from the packaged version: {installed}')
            else:
                temporary = Path(directory) / name
                shutil.copyfile(bundled, temporary)
                temporary.replace(installed)
        publish(output, resources, staged_output, staged_resources, overwrite)
    return len(diagrams)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('--output', type=Path, help='Default: project design/<source-name>.html')
    parser.add_argument('--title')
    parser.add_argument('--overwrite', action='store_true')
    parser.add_argument('--require-source-links', action='store_true',
                        help='Require a non-empty source-map on every flowchart.')
    args = parser.parse_args()
    try:
        source = args.source.resolve()
        cwd = Path.cwd()
        project = next((folder for folder in (cwd, *cwd.parents) if (folder / '.git').exists()), cwd)
        output = (args.output or project / 'design' / source.with_suffix('.html').name).resolve()
        count = generate(args.source, output, args.title, args.overwrite, args.require_source_links)
    except (ValueError, OSError) as error:
        parser.exit(1, f'Error: {error}\n')
    print(f'Generated {output.resolve()} ({count} flowcharts).')
    print('Offline resources: assets/; keep it next to the HTML.')


if __name__ == '__main__':
    main()
