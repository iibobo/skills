#!/usr/bin/env python3
"""Generate or verify an offline diagram set with the installed drawing skills."""
import argparse
import hashlib
import html
from html.parser import HTMLParser
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory
from urllib.parse import quote, unquote, urlsplit
from zipfile import BadZipFile, ZIP_DEFLATED, ZipFile

SCRIPTS = Path(__file__).resolve().parent
SKILLS = SCRIPTS.parents[1]
KINDS = {
    'class-diagrams': (r'classDiagram\b', '类图'),
    'sequence-diagrams': (r'sequenceDiagram\b', '时序图'),
    'flowcharts': (r'(?:flowchart|graph)\b', '流程图'),
}
VIEWPORT = '1440,1000'
MIN_FIT_PERCENT = 60
MERMAID_FENCE = re.compile(r'^```mermaid[^\S\n]*\n(.*?)\n```[ \t]*$', re.M | re.S)


def diagram_kinds(markdown):
    blocks = MERMAID_FENCE.findall(markdown)
    return [kind for kind, (prefix, _) in KINDS.items()
            if any(re.match(r'\s*' + prefix, block) for block in blocks)]


def renderer(kind):
    path = SKILLS / ('render-' + kind) / 'scripts/render_diagrams.py'
    if not path.is_file():
        raise ValueError(f'Install render-{kind} alongside render-flowcharts: {path}')
    spec = importlib.util.spec_from_file_location(kind, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def write_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def sequence_mapping(module, markdown, symbols, aliases):
    names = {}
    for key, symbol in symbols.items():
        for name in {key, symbol['className'], re.split(r'[.$]', symbol['className'])[-1]}:
            names.setdefault(name, set()).add(key)

    diagrams = []
    for diagram in module.extract_diagrams(markdown):
        actors, messages = module.navigation_items(diagram['source'])
        participants, actor_symbols = {}, {}
        for actor, label in actors.items():
            candidates = names.get(label, set()) or names.get(actor, set())
            if actor in aliases:
                candidates = {aliases[actor]}
            if len(candidates) > 1:
                raise ValueError(f"{diagram['title']}: ambiguous participant {actor!r}; set participants.{actor}")
            item = {'label': label}
            if candidates:
                symbol = next(iter(candidates))
                actor_symbols[actor] = symbol
                item['links'] = [{'text': label, 'symbol': symbol}]
            else:
                item['reason'] = 'External or conceptual participant'
            participants[actor] = item

        mapped_messages = []
        for sender, receiver, label in messages:
            item = {'from': sender, 'to': receiver, 'label': label}
            symbol = actor_symbols.get(receiver)
            methods = symbols[symbol].get('methods', {}) if symbol else {}
            signature = re.sub(r'\s+', '', label)
            matches = [method for method in methods if re.sub(r'\s+', '', method) == signature]
            if len(matches) == 1:
                item['links'] = [{'text': label, 'symbol': symbol, 'method': matches[0]}]
            elif symbol and re.fullmatch(r'[\w$]+\s*\(.*\)', label):
                raise ValueError(f"{diagram['title']}: cannot uniquely map {receiver}: {label}; "
                                 'check the symbol signatures or supply --sequence-map')
            else:
                item['reason'] = 'Return value, event or external call'
            mapped_messages.append(item)
        diagrams.append({'sourceHash': module.source_hash(diagram['source']),
                         'participants': participants, 'messages': mapped_messages})
    return {'symbols': symbols, 'diagrams': diagrams}


def flow_source(module, markdown, mappings, symbols):
    if not mappings:
        return markdown
    diagrams, lines = module.read_flowcharts(markdown)
    diagram_keys = {}
    for index, diagram in enumerate(diagrams):
        ids = re.findall(r'^[ \t]*%%[ \t]+source-id:[ \t]*([^\n]*)$', diagram['source'], re.M)
        if len(ids) > 1 or (ids and not re.fullmatch(r'[\w.-]+', ids[0].strip())):
            raise ValueError(f"{diagram['title']}: provide one valid source-id")
        key = ids[0].strip() if ids else diagram['title']
        diagram_keys.setdefault(key, []).append(index)

    updated = markdown.splitlines(keepends=True)
    insertions = []
    for title, nodes in mappings.items():
        matches = diagram_keys.get(title, [])
        if len(matches) != 1:
            raise ValueError(f'Expected exactly one flowchart with source-id or title {title!r}')
        index = matches[0]
        if re.search(r'^\s*%{1,2}[ \t]+source-map:', diagrams[index]['source'], re.M):
            raise ValueError(f'{title}: choose shared or inline flowchart mappings')
        entries = {}
        for node, target in nodes.items():
            entries[node] = {'className': symbols[target['symbol']]['className'], 'line': target['line']}
        insertions.append((lines[index], '    %% source-map: ' + json.dumps(entries, ensure_ascii=False) + '\n'))
    for line, directive in sorted(insertions, reverse=True):
        updated.insert(line, directive)
    return ''.join(updated)


class OfflinePage(HTMLParser):
    def __init__(self):
        super().__init__()
        self.references = []
        self.links = []

    def handle_starttag(self, tag, attributes):
        attrs = dict(attributes)
        if tag == 'script' and attrs.get('src'):
            self.references.append(attrs['src'])
        if tag in ('a', 'link') and attrs.get('href'):
            self.references.append(attrs['href'])
        if tag == 'a' and attrs.get('href'):
            self.links.append(attrs['href'])


def static_check(page, viewer=True, required_links=()):
    base = page.parent.resolve()
    parser = OfflinePage()
    source = page.read_text(encoding='utf-8')
    parser.feed(source)
    problems = []
    for reference in parser.references:
        url = urlsplit(reference)
        if url.scheme or url.netloc or not url.path:
            continue
        if not (base / unquote(url.path)).is_file():
            problems.append(reference)
    if required_links:
        targets = set()
        for url in map(urlsplit, parser.links):
            if not url.scheme and not url.netloc and url.path:
                targets.add((base / unquote(url.path)).resolve())
        for target in sorted(set(required_links) - targets):
            problems.append(f'Missing index link: {target.relative_to(base).as_posix()}')
    if viewer and (not parser.references or 'id="diagram-data"' not in source):
        problems.append('Expected a generated diagram viewer')
    return source, problems


def find_browser():
    for name in ('google-chrome', 'chromium', 'chromium-browser', 'chrome'):
        if path := shutil.which(name):
            return path
    candidates = [Path('/Applications/Google Chrome.app/Contents/MacOS/Google Chrome')]
    candidates.extend(Path(os.environ[var]) / 'Google/Chrome/Application/chrome.exe'
                      for var in ('PROGRAMFILES', 'PROGRAMFILES(X86)', 'LOCALAPPDATA') if var in os.environ)
    return next((str(path) for path in candidates if path.is_file()), None)


def browser_check(page, source, browser, work, export_svg):
    scratch = work / page.stem
    scratch.mkdir()
    probe = scratch / 'probe.html'
    base = f'<base href="{html.escape(page.as_uri(), quote=True)}">'
    script = (SCRIPTS / 'verify_diagrams.js').read_text(encoding='utf-8')
    source = re.sub(r'<head\b[^>]*>', lambda match: match[0] + base, source, count=1, flags=re.I)
    source = re.sub(r'</body\s*>', lambda match: f'<script>{script}</script>' + match[0],
                    source, count=1, flags=re.I)
    probe.write_text(source, encoding='utf-8')
    command = [browser, '--headless', '--no-first-run', '--disable-background-networking',
               '--window-size=' + VIEWPORT, '--virtual-time-budget=4000',
               '--user-data-dir=' + str(scratch / 'profile'), '--dump-dom', probe.as_uri()]
    try:
        process = subprocess.run(command, capture_output=True, encoding='utf-8', errors='replace', timeout=15)
    except (OSError, subprocess.TimeoutExpired) as error:
        return {'status': 'browser_unavailable', 'error': str(error)}
    match = re.search(r'<pre id="diagram-check-result">(.*?)</pre>', process.stdout, re.S)
    if not match:
        if process.returncode or not process.stdout:
            return {'status': 'browser_unavailable', 'error': 'Browser did not return a page',
                    'browserExitCode': process.returncode}
        return {'status': 'failed', 'error': 'Viewer did not complete its browser probe'}

    result = json.loads(html.unescape(match[1]))
    failed = bool(result.get('error'))
    for index, row in enumerate(result['diagrams'], 1):
        svg = row.pop('svg', None)
        failed |= bool(row.get('missingNodes') or row.get('sourceLinkError') or row.get('error'))
        if row.get('fitPercent', 100) < MIN_FIT_PERCENT:
            row['layout'] = 'review_readability'
        if svg and export_svg:
            output = page.parent / 'svg' / f'{page.stem}-{index}.svg'
            output.parent.mkdir(exist_ok=True)
            output.write_text(svg, encoding='utf-8')
            row['svgFile'] = output.relative_to(page.parent).as_posix()
    result['status'] = 'failed' if failed else 'passed'
    return result


def check_pages(directory, browser, require_browser, export_svg=False, static_only=False, kinds=()):
    report = {'status': 'passed', 'viewport': VIEWPORT, 'ideaNavigation': 'not_checked', 'pages': {}}
    saved_report = directory / 'check.json'
    saved = json.loads(saved_report.read_text(encoding='utf-8')) if saved_report.is_file() else {}
    expected = {f'{kind}.html' for kind in kinds} | set(saved.get('pages', {}))
    source_file = directory / 'source.md'
    if not expected and source_file.is_file():
        expected = {f'{kind}.html' for kind in diagram_kinds(source_file.read_text(encoding='utf-8'))}
    with TemporaryDirectory(prefix='diagram-check-') as temp:
        for kind in KINDS:
            page = directory / (kind + '.html')
            if not page.is_file():
                if page.name in expected:
                    report['pages'][page.name] = {'status': 'failed', 'error': 'Viewer missing'}
                continue
            source, issues = static_check(page)
            if issues:
                item = {'status': 'failed', 'missingResources': issues}
            elif browser:
                item = browser_check(page, source, browser, Path(temp), export_svg)
                item['static'] = 'passed'
                if item['status'] == 'browser_unavailable':
                    report['browserFailure'] = {
                        'page': page.name,
                        'error': item['error'],
                        **({'exitCode': item['browserExitCode']} if 'browserExitCode' in item else {}),
                    }
                    browser = None
            else:
                item = {'status': 'static_only' if static_only else 'browser_unavailable', 'static': 'passed'}
            report['pages'][page.name] = item
    states = {page['status'] for page in report['pages'].values()}
    if not states or 'failed' in states or require_browser and 'browser_unavailable' in states:
        report['status'] = 'failed'
        if not states:
            report['error'] = 'No generated diagram viewers found'
    elif 'browser_unavailable' in states:
        report['status'] = 'browser_unavailable'
    elif states == {'static_only'}:
        report['status'] = 'static_only'
    if (directory / 'diagrams.zip').is_file():
        report['archive'] = 'diagrams.zip'
    index = directory / 'index.html'
    if index.is_file():
        report['entry'] = index.name
        _, issues = static_check(index, viewer=False)
        if issues:
            report['indexMissingResources'] = issues
            report['status'] = 'failed'
    else:
        if index.name in saved.get('generatedPaths', []):
            report['indexMissingResources'] = [index.name]
            report['status'] = 'failed'
    return report


def bundle_paths(directory):
    return {path.relative_to(directory).as_posix() for path in directory.rglob('*')}


def check_replacement(output, overwrite):
    if output.is_symlink() or (output.exists() and not output.is_dir()):
        raise ValueError(f'Use a regular diagram-set directory: {output}')
    if not output.exists():
        return
    if not overwrite:
        raise ValueError(f'Output exists: {output}; use --overwrite for an existing generated diagram set')
    report_path = output / 'check.json'
    if report_path.is_symlink() or not report_path.is_file() or any(path.is_symlink() for path in output.rglob('*')):
        raise ValueError(f'Cannot verify generated output at {output}; choose a new directory')
    previous = json.loads(report_path.read_text(encoding='utf-8'))
    expected = previous.get('generatedPaths')
    digests = previous.get('generatedSha256')
    if not isinstance(expected, list) or not isinstance(digests, dict):
        raise ValueError(f'No generated file inventory with checksums in {output}; choose a new directory')
    existing = bundle_paths(output)
    extra = existing - set(expected)
    if extra:
        raise ValueError(f'Unexpected files in {output}: {", ".join(sorted(extra))}; choose a new directory')
    for name in sorted(existing - {'check.json'}):
        file = output / name
        if file.is_dir() and name not in digests:
            continue
        if not file.is_file() or sha256(file) != digests.get(name):
            raise ValueError(f'Generated file was modified or has no checksum: {file}; preserve it separately before updating')


def publish_set(bundle, output, overwrite):
    lock = output.parent / f'.{output.name}.diagram-set.lock'
    try:
        lock.mkdir()
    except FileExistsError as error:
        raise ValueError(f'Another generation is using {output}; retry after it finishes') from error
    previous = lock / 'previous'
    try:
        check_replacement(output, overwrite)
        if output.exists():
            output.rename(previous)
        try:
            bundle.rename(output)
        except BaseException:
            if previous.exists():
                previous.rename(output)
            raise
        if previous.exists():
            shutil.rmtree(previous)
    finally:
        if not previous.exists():
            lock.rmdir()


def write_index(bundle, markdown, kinds):
    heading = re.search(r'^#[ \t]+(.+?)\s*$', markdown, re.M)
    title = html.escape(heading[1] if heading else '离线图集')
    links = ''.join(f'<li><a href="{kind}.html">{KINDS[kind][1]}</a></li>' for kind in kinds)
    page = (f'<!doctype html><html lang="zh-CN"><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width, initial-scale=1">'
            f'<title>{title}</title><main><h1>{title}</h1><ul>{links}</ul></main></html>\n')
    (bundle / 'index.html').write_text(page, encoding='utf-8')


PROJECT_INDEX = '<!-- iibobo-skills: project index -->'


def project_index(design, diagnostics=None):
    sections = []
    for topic in sorted(design.iterdir()):
        if topic.is_symlink() or topic.name.startswith('.') or topic.name == 'assets':
            continue
        generated = topic if (topic / 'check.json').is_file() else topic / 'generated'
        report_file = generated / 'check.json'
        if generated.is_symlink() or report_file.is_symlink() or not report_file.is_file():
            continue
        try:
            report = json.loads(report_file.read_text(encoding='utf-8'))
            if not isinstance(report, dict) or not isinstance(report.get('pages'), dict):
                raise ValueError('Expected a diagram check report')
        except (OSError, ValueError) as error:
            if diagnostics is not None:
                diagnostics['invalidReports'][report_file.relative_to(design).as_posix()] = str(error)
            continue
        links = []
        for kind, (_, label) in KINDS.items():
            page = generated / f'{kind}.html'
            if page.name not in report['pages']:
                continue
            relative = page.relative_to(design).as_posix()
            if not page.is_symlink() and page.is_file():
                links.append(f'<li><a href="{quote(relative)}">{label}</a></li>')
            elif diagnostics is not None:
                diagnostics['missingPages'].append(relative)
        if links:
            name = html.escape(str(report.get('title') or topic.name))
            sections.append(f'<section><h2>{name}</h2><ul>{"".join(links)}</ul></section>')
    return ('<!doctype html><html lang="zh-CN"><meta charset="utf-8">' + PROJECT_INDEX
            + '<meta name="viewport" content="width=device-width, initial-scale=1">'
            + '<title>项目图集</title><main><h1>项目图集</h1>' + ''.join(sections) + '</main></html>\n')


def writable_index(design):
    index = design / 'index.html'
    if index.is_symlink() or (index.exists() and PROJECT_INDEX not in index.read_text(encoding='utf-8')):
        raise ValueError(f'Existing index is not managed by iibobo-skills: {index}')
    return index


def reindex_project(design):
    if not design.is_dir():
        raise ValueError(f'Expected a design directory: {design}')
    lock = design / '.diagram-index.lock'
    try:
        lock.mkdir()
    except FileExistsError as error:
        raise ValueError(f'Another generation is updating {design}; retry after it finishes') from error
    temporary = lock / 'index.html'
    try:
        index = writable_index(design)
        report = {'status': 'passed', 'output': str(design), 'entry': index.name,
                  'missingPages': [], 'invalidReports': {}}
        temporary.write_text(project_index(design, report), encoding='utf-8')
        temporary.replace(index)
        if report['missingPages'] or report['invalidReports']:
            report['status'] = 'warnings'
        return report
    finally:
        temporary.unlink(missing_ok=True)
        lock.rmdir()


def sha256(file):
    return hashlib.sha256(file.read_bytes()).hexdigest()


def version_viewers(bundle, staged_assets, kinds):
    versions = {}
    for kind in kinds:
        directory = staged_assets / 'viewers' / kind
        scripts = sorted(directory.glob('*.js'))
        digest = hashlib.sha256()
        for script in scripts:
            digest.update(script.name.encode('utf-8'))
            digest.update(b'\0')
            digest.update(bytes.fromhex(sha256(script)))
        version = 'v-' + digest.hexdigest()[:16]
        versions[kind] = version
        (directory / version).mkdir()
        for script in scripts:
            script.rename(directory / version / script.name)

        page = bundle / f'{kind}.html'
        content = page.read_text(encoding='utf-8')
        for script in scripts:
            old = f'src="assets/viewers/{kind}/{script.name}"'
            new = f'src="assets/viewers/{kind}/{version}/{script.name}"'
            content = content.replace(old, new)
        content = content.replace(f'assets/viewers/{kind}/sources/', f'../assets/viewers/{kind}/sources/')
        page.write_text(content.replace('src="assets/', 'src="../assets/'), encoding='utf-8')
    return versions


def topic_products(topic, overwrite):
    report_file = topic / 'check.json'
    legacy = topic / 'generated'
    if report_file.is_symlink() or legacy.is_symlink():
        raise ValueError(f'Expected regular generated paths in {topic}')
    if legacy.exists():
        check_replacement(legacy, overwrite)
    previous = json.loads(report_file.read_text(encoding='utf-8')) if report_file.is_file() else {}
    paths = set(previous.get('generatedPaths', []))
    digests = previous.get('generatedSha256', {})
    if report_file.exists():
        if not overwrite:
            raise ValueError(f'Output exists: {topic}; update with --overwrite')
        if 'check.json' not in paths:
            raise ValueError(f'No generated file inventory in {topic}')
    products = {'check.json', 'svg', *(f'{kind}.html' for kind in KINDS)}
    existing = set()
    for name in sorted(products):
        path = topic / name
        if path.is_symlink():
            raise ValueError(f'Expected a regular generated path: {path}')
        if not path.exists():
            continue
        if name not in paths:
            raise ValueError(f'Path is not recorded as generated: {path}')
        if name == 'svg':
            if not path.is_dir():
                raise ValueError(f'Expected a directory: {path}')
            unexpected = [file for file in path.rglob('*')
                          if file.is_symlink() or file.relative_to(topic).as_posix() not in paths]
            if unexpected:
                raise ValueError(f'Unexpected files in {path}: {", ".join(str(file) for file in unexpected)}')
        elif not path.is_file():
            raise ValueError(f'Expected a file: {path}')
        files = sorted(path.rglob('*')) if name == 'svg' else [path]
        for file in files:
            digest = digests.get(file.relative_to(topic).as_posix())
            if digest and (not file.is_file() or sha256(file) != digest):
                raise ValueError(f'Generated file was modified: {file}; preserve it separately before updating')
        existing.add(name)
    if legacy.exists():
        existing.add('generated')
    return sorted(existing)


def replace_topic(bundle, topic, index, overwrite, lock):
    previous = lock / 'previous'
    previous.mkdir()
    moved, installed = [], []
    try:
        for name in topic_products(topic, overwrite):
            (topic / name).rename(previous / name)
            moved.append(name)
        for file in sorted(bundle.iterdir()):
            file.rename(topic / file.name)
            installed.append(file.name)
        temporary = lock / 'index.html'
        temporary.write_text(project_index(index.parent), encoding='utf-8')
        temporary.replace(index)
    except BaseException:
        for name in reversed(installed):
            (topic / name).rename(bundle / name)
        for name in reversed(moved):
            (previous / name).rename(topic / name)
        raise
    finally:
        if not any(previous.iterdir()):
            previous.rmdir()
    if previous.exists():
        shutil.rmtree(previous)


def publish_project(bundle, output, work, overwrite, staged_assets, inputs):
    design = output.parent
    lock = design / '.diagram-index.lock'
    try:
        lock.mkdir()
    except FileExistsError as error:
        raise ValueError(f'Another generation is updating {design}; retry after it finishes') from error
    try:
        index = writable_index(design)
        topic_products(output, overwrite)
        copies = []
        for file in staged_assets.rglob('*'):
            if not file.is_file():
                continue
            target = design / 'assets' / file.relative_to(staged_assets)
            if target.resolve() != target:
                raise ValueError(f'Shared asset path uses a symbolic link: {target}')
            if target.exists() and target.read_bytes() != file.read_bytes():
                raise ValueError(f'Shared asset differs from the packaged file: {target}')
            if not target.exists():
                copies.append((file, target))
        for source, target in inputs:
            if source == target:
                continue
            if target.is_symlink() or (target.exists() and target.read_bytes() != source.read_bytes()):
                raise ValueError(f'Use the existing project input directly: {target}')
            if not target.exists():
                copies.append((source, target))
        for number, (source, target) in enumerate(copies):
            target.parent.mkdir(parents=True, exist_ok=True)
            temporary = work / f'copy-{number}'
            shutil.copyfile(source, temporary)
            temporary.replace(target)
        output.mkdir(exist_ok=True)
        replace_topic(bundle, output, index, overwrite, lock)
    finally:
        if not (lock / 'previous').exists():
            (lock / 'index.html').unlink(missing_ok=True)
            lock.rmdir()


def render_set(source, output, mapping_path, sequence_path, browser, require_browser, archive,
               overwrite=False, static_only=False, project_layout=False):
    for input_path in (source, mapping_path, sequence_path):
        if input_path is not None and input_path.resolve().is_relative_to(output):
            relative = input_path.resolve().relative_to(output)
            if not project_layout or relative.parts[0] in ('generated', 'svg', 'check.json'):
                raise ValueError(f'Move the input outside generated paths before rendering: {input_path}')
    markdown = source.read_text(encoding='utf-8')
    raw = json.loads(mapping_path.read_text(encoding='utf-8')) if mapping_path else {}
    symbols = raw.get('symbols', raw)
    aliases = raw.get('participants', {}) if 'symbols' in raw else {}
    if set(aliases.values()) - symbols.keys():
        raise ValueError('participants aliases must reference a symbol key')
    kinds = diagram_kinds(markdown)
    if not kinds:
        raise ValueError('No supported fenced Mermaid diagrams found')
    if project_layout:
        topic_products(output, overwrite)
    else:
        check_replacement(output, overwrite)
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix='.diagram-set-', dir=output.parent) as temp:
        work = Path(temp)
        bundle = work / 'bundle'
        bundle.mkdir(parents=True)
        errors = {}
        for kind in kinds:
            try:
                module = renderer(kind)
                page = bundle / (kind + '.html')
                options = {'title': KINDS[kind][1]}
                input_file = source
                if kind == 'class-diagrams' and mapping_path:
                    options['source_map'] = work / 'classes.json'
                    write_json(options['source_map'], symbols)
                    options['require_source_links'] = True
                elif kind == 'sequence-diagrams':
                    if sequence_path:
                        options['source_map'] = sequence_path
                    elif mapping_path:
                        options['source_map'] = work / 'sequences.json'
                        write_json(options['source_map'], sequence_mapping(module, markdown, symbols, aliases))
                elif kind == 'flowcharts' and mapping_path:
                    input_file = work / 'flowcharts.md'
                    input_file.write_text(flow_source(module, markdown, raw.get('flowcharts', {}) if 'symbols' in raw else {},
                                                      symbols), encoding='utf-8')
                    options['require_source_links'] = True
                module.generate(input_file, page, **options)
            except (ValueError, TypeError, OSError, KeyError, AttributeError) as error:
                errors[kind] = str(error)
        if errors:
            return {'status': 'failed', 'phase': 'generate', 'errors': errors,
                    'error': '; '.join(f'{kind}: {message}' for kind, message in errors.items())}
        if project_layout:
            staged_assets = work / 'assets'
            (bundle / 'assets').rename(staged_assets)
            versions = version_viewers(bundle, staged_assets, kinds)
        else:
            write_index(bundle, markdown, kinds)
        report = check_pages(bundle, browser, require_browser, export_svg=True, static_only=static_only, kinds=kinds)
        if report['status'] != 'failed':
            inventory = bundle_paths(bundle) | {'check.json'}
            if archive:
                report['archive'] = 'diagrams.zip'
                inventory.add(report['archive'])
            if project_layout:
                heading = re.search(r'^#[ \t]+(.+?)\s*$', markdown, re.M)
                report['title'] = heading[1] if heading else source.stem
                report['entry'] = '../index.html'
                report['viewerVersions'] = versions
            report['generatedSha256'] = {
                name: sha256(bundle / name) for name in sorted(inventory)
                if (bundle / name).is_file()
            }
            write_json(bundle / 'check.json', {**report, 'generatedPaths': sorted(inventory)})
            if archive:
                with ZipFile(bundle / report['archive'], 'x', ZIP_DEFLATED) as package:
                    for file in sorted(bundle.rglob('*')):
                        if file.is_file() and file != Path(package.filename):
                            package.write(file, file.relative_to(bundle))
                report['generatedSha256'][report['archive']] = sha256(bundle / report['archive'])
                write_json(bundle / 'check.json', {**report, 'generatedPaths': sorted(inventory)})
            if project_layout:
                inputs = [(source, output / f'{source.stem}.md')]
                if mapping_path:
                    inputs.append((mapping_path.resolve(), output / f'{source.stem}.symbols.json'))
                if sequence_path:
                    inputs.append((sequence_path.resolve(), output / f'{source.stem}.sequence.json'))
                publish_project(bundle, output, work, overwrite, staged_assets, inputs)
            else:
                publish_set(bundle, output, overwrite)
            report['output'] = str(output)
        return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    render = commands.add_parser('render', help='Render mixed Mermaid Markdown into a new directory')
    render.add_argument('source', type=Path)
    render.add_argument('--output', type=Path, help='Portable directory override; default: design/<source-name>/')
    render.add_argument('--source-map', type=Path, help='Shared symbol map for code diagrams')
    render.add_argument('--sequence-map', type=Path, help='Explicit sequence map for uncommon labels or calls')
    render.add_argument('--zip', action='store_true', help='Write a portable ZIP alongside the viewers')
    render.add_argument('--overwrite', action='store_true', help='Replace a verified generated diagram set')
    check = commands.add_parser('check', help='Check a generated diagram set')
    check.add_argument('directory', type=Path)
    reindex = commands.add_parser('reindex', help='Rebuild the project index without rendering diagrams')
    reindex.add_argument('directory', type=Path, nargs='?', help='Default: project design/')
    for command in (render, check):
        browser = command.add_mutually_exclusive_group()
        browser.add_argument('--browser', help='Chrome or Chromium executable')
        browser.add_argument('--static-only', action='store_true', help='Skip the optional browser probe')
        command.add_argument('--require-browser', action='store_true', help='Fail if a browser probe is unavailable')
    args = parser.parse_args()
    if args.command == 'reindex':
        cwd = Path.cwd()
        project = next((folder for folder in (cwd, *cwd.parents) if (folder / '.git').exists()), cwd)
        try:
            report = reindex_project((args.directory or project / 'design').resolve())
        except (OSError, ValueError) as error:
            report = {'status': 'failed', 'error': str(error)}
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 1 if report['status'] == 'failed' else 0
    if args.static_only and args.require_browser:
        parser.error('--static-only cannot be combined with --require-browser')
    browser = None if args.static_only else (args.browser or find_browser())
    try:
        if args.command == 'render':
            cwd = Path.cwd()
            project = next((folder for folder in (cwd, *cwd.parents) if (folder / '.git').exists()), cwd)
            source = args.source.resolve()
            project_layout = args.output is None
            design = (project / 'design').resolve()
            if project_layout and (source.stem in ('assets', 'index.html') or source.stem.startswith('.')):
                raise ValueError(f'Choose a different theme name: {source.stem}')
            if project_layout and args.zip:
                raise ValueError('Use --output with --zip to build a standalone portable archive')
            destination = args.output or design / source.stem
            if project_layout and (destination.is_symlink() or destination.exists() and not destination.is_dir()):
                raise ValueError(f'Expected a regular theme directory: {destination}')
            output = destination.parent.resolve() / destination.name
            mapping = args.source_map
            companion = source.with_suffix('.symbols.json')
            if project_layout and mapping is None and companion.is_file():
                mapping = companion
            sequence_mapping_file = args.sequence_map
            companion = source.with_suffix('.sequence.json')
            if project_layout and sequence_mapping_file is None and companion.is_file():
                sequence_mapping_file = companion
            report = render_set(source, output, mapping, sequence_mapping_file,
                                browser, args.require_browser, args.zip, args.overwrite, args.static_only, project_layout)
        else:
            directory = args.directory.resolve()
            generated = directory / 'generated'
            if not (directory / 'check.json').is_file() and (generated / 'check.json').is_file():
                directory = generated
            report = check_pages(directory, browser, args.require_browser, static_only=args.static_only)
            saved_report = directory / 'check.json'
            if saved_report.is_file():
                entry = json.loads(saved_report.read_text(encoding='utf-8')).get('entry')
                if entry in ('../index.html', '../../index.html'):
                    index = directory / entry
                    if index.is_file() and PROJECT_INDEX in index.read_text(encoding='utf-8'):
                        report['entry'] = entry
                        required = [(directory / name).resolve() for name in report['pages']
                                    if (directory / name).is_file()]
                        _, issues = static_check(index, viewer=False, required_links=required)
                        if issues:
                            report['indexMissingResources'] = issues
                            report['status'] = 'failed'
                    else:
                        report['indexMissingResources'] = [entry]
                        report['status'] = 'failed'
    except (ValueError, TypeError, OSError, KeyError, AttributeError, BadZipFile) as error:
        report = {'status': 'failed', 'error': str(error)}
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 1 if report['status'] == 'failed' else 0


if __name__ == '__main__':
    raise SystemExit(main())
