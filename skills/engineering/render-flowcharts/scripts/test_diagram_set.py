import json
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

import diagram_set
import render_diagrams

COMMAND = Path(__file__).with_name('diagram_set.py')
FENCE = chr(96) * 3
MARKDOWN = f'''# 台账附件

## 类型

{FENCE}mermaid
classDiagram
  class Worker {{
    +run(input)
  }}
{FENCE}

## 调度执行

{FENCE}mermaid
sequenceDiagram
  participant A as 调度平台
  participant W as nowrap: Worker
  A->>W: run(input)
  W-->>A: 完成
{FENCE}

## 附件流程

{FENCE}mermaid
flowchart TB
  %% source-id: export-flow
  Start(["开始"]) --> Done(["结束"])
{FENCE}
'''


class DiagramSetTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.source = self.root / '台账.md'
        self.source.write_text(MARKDOWN, encoding='utf-8')
        self.output = self.root / '图集'
        self.mapping = self.root / '映射.json'
        self.mapping.write_text(json.dumps({
            'symbols': {'Worker': {
                'className': 'example.Worker',
                'methods': {
                    'run(input)': {'methodName': 'run', 'parameterTypes': ['example.Input']},
                    'run(flag)': {'methodName': 'run', 'parameterTypes': ['boolean']},
                },
            }},
            'participants': {'W': 'Worker'},
            'flowcharts': {'export-flow': {'Start': {'symbol': 'Worker', 'line': 24}}},
        }), encoding='utf-8')

    def cli(self, *args):
        return subprocess.run([sys.executable, COMMAND, *args], capture_output=True, encoding='utf-8')

    def render(self, *args):
        return self.cli('render', self.source, '--source-map', self.mapping,
                        '--output', self.output, *args)

    def test_default_output_is_project_design_even_with_an_external_source(self):
        project = self.root / '项目'
        working = project / 'nested' / 'work'
        working.mkdir(parents=True)
        (project / '.git').touch()  # Worktrees have a .git file, standard clones have a directory.
        result = subprocess.run([sys.executable, COMMAND, 'render', self.source, '--static-only'],
                                cwd=working, capture_output=True, encoding='utf-8')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(Path(json.loads(result.stdout)['output']), project / 'design' / self.source.stem)

        skills = COMMAND.parents[2]
        for name in ('class-diagrams', 'sequence-diagrams', 'flowcharts'):
            with self.subTest(kind=name):
                source = self.root / f'standalone-{name}.md'
                source.write_text(MARKDOWN, encoding='utf-8')
                script = skills / f'render-{name}/scripts/render_diagrams.py'
                result = subprocess.run([sys.executable, script, source], cwd=working,
                                        capture_output=True, encoding='utf-8')
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertTrue((project / 'design' / source.with_suffix('.html').name).is_file())

    def test_topics_share_index_and_assets_and_preserve_inputs_on_update(self):
        (self.root / '.git').touch()
        design = self.root / 'design'
        first = design / '附件'
        second = design / '提醒'
        first.mkdir(parents=True)
        second.mkdir()
        source = first / '附件.md'
        source.write_text(MARKDOWN, encoding='utf-8')
        mapping = first / '附件.symbols.json'
        mapping.write_bytes(self.mapping.read_bytes())
        other = second / '提醒.md'
        other.write_text(MARKDOWN.replace('# 台账附件', '# 台账提醒'), encoding='utf-8')

        def invoke(path, *args):
            return subprocess.run([sys.executable, COMMAND, 'render', path, '--static-only', *args],
                                  cwd=self.root, capture_output=True, encoding='utf-8')

        for result in (invoke(source), invoke(other)):
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertEqual(json.loads(result.stdout)['entry'], '../index.html')
        index = design / 'index.html'
        self.assertEqual(index.read_text().count('/class-diagrams.html'), 2)
        self.assertEqual(len(list(design.rglob('mermaid-*.min.js'))), 1)
        for path in (first, second):
            page = path / 'class-diagrams.html'
            self.assertIn('src="../assets/shared/', page.read_text())
            self.assertFalse((path / 'index.html').exists())

        source.write_text(MARKDOWN.replace('附件流程', '归档流程'), encoding='utf-8')
        result = invoke(source, '--overwrite')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('归档流程', source.read_text())
        self.assertEqual(mapping.read_bytes(), self.mapping.read_bytes())
        self.assertEqual(index.read_text().count('/class-diagrams.html'), 2)
        result = self.cli('check', first, '--static-only')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(json.loads(result.stdout)['entry'], '../index.html')

    def test_migrates_nested_theme_and_refuses_manual_viewer(self):
        (self.root / '.git').touch()
        theme = self.root / 'design' / '台账'
        theme.mkdir(parents=True)
        source = theme / self.source.name
        source.write_bytes(self.source.read_bytes())
        legacy = theme / 'generated'
        result = self.cli('render', source, '--output', legacy, '--static-only')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        notes = theme / 'notes.md'
        notes.write_text('Keep this file', encoding='utf-8')
        viewer = theme / 'flowcharts.html'
        viewer.write_text('Handwritten page', encoding='utf-8')
        command = [sys.executable, COMMAND, 'render', source, '--static-only', '--overwrite']
        result = subprocess.run(command, cwd=self.root, capture_output=True, encoding='utf-8')
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn('not recorded as generated', result.stdout)
        self.assertEqual(viewer.read_text(), 'Handwritten page')
        self.assertTrue(legacy.is_dir())
        viewer.unlink()
        result = subprocess.run(command, cwd=self.root, capture_output=True, encoding='utf-8')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertFalse(legacy.exists())
        self.assertTrue(viewer.is_file())
        self.assertEqual(source.read_bytes(), self.source.read_bytes())
        self.assertEqual(notes.read_text(), 'Keep this file')

    def test_viewer_versions_follow_script_content(self):
        def create_version(bundle, script_text):
            bundle.mkdir()
            assets = bundle / 'assets'
            directory = assets / 'viewers' / 'flowcharts'
            directory.mkdir(parents=True)
            (directory / 'viewer.js').write_text(script_text, encoding='utf-8')
            page = bundle / 'flowcharts.html'
            page.write_text('<script src="assets/viewers/flowcharts/viewer.js"></script>', encoding='utf-8')
            version = diagram_set.version_viewers(bundle, assets, ['flowcharts'])['flowcharts']
            self.assertIn(f'../assets/viewers/flowcharts/{version}/viewer.js', page.read_text())
            self.assertEqual((directory / version / 'viewer.js').read_text(), script_text)
            return version
        first = create_version(self.root / 'first', '// first viewer')
        self.assertEqual(create_version(self.root / 'same', '// first viewer'), first)
        self.assertNotEqual(create_version(self.root / 'changed', '// updated viewer'), first)

    def test_reindex_and_modified_output_protection(self):
        (self.root / '.git').touch()
        design = self.root / 'design'
        command = [sys.executable, COMMAND, 'render', self.source, '--static-only']
        result = subprocess.run(command, cwd=self.root, capture_output=True, encoding='utf-8')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        theme = design / self.source.stem
        html_file = theme / 'flowcharts.html'
        edited = html_file.read_text() + '\n<!-- user edit -->'
        html_file.write_text(edited, encoding='utf-8')
        result = subprocess.run([*command, '--overwrite'], cwd=self.root, capture_output=True, encoding='utf-8')
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn('Generated file was modified', result.stdout)
        self.assertEqual(html_file.read_text(), edited)

        html_file.unlink()
        moved = design / 'renamed-theme'
        theme.rename(moved)
        result = self.cli('reindex', design)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report['missingPages'], ['renamed-theme/flowcharts.html'])
        index = (design / 'index.html').read_text()
        self.assertIn('renamed-theme/class-diagrams.html', index)
        self.assertNotIn('flowcharts.html', index)

    def test_shared_mapping_and_offline_zip(self):
        result = self.render('--static-only', '--zip')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report['status'], 'static_only')
        self.assertEqual(report['ideaNavigation'], 'not_checked')
        self.assertEqual(len(report['pages']), 3)
        self.assertEqual(report['entry'], 'index.html')
        self.assertEqual(report['archive'], 'diagrams.zip')
        for item in report['pages'].values():
            self.assertEqual(item['static'], 'passed')
        with ZipFile(self.output / 'diagrams.zip') as package:
            self.assertIsNone(package.testzip())
            self.assertIn('href="class-diagrams.html"', package.read('index.html').decode())
            pages = [package.read(f'{kind}.html').decode() for kind in
                     ('class-diagrams', 'sequence-diagrams', 'flowcharts')]
            link_pattern = r'id="sequence-links" type="application/json">(.*?)</script>'
            scenes = json.loads(re.search(link_pattern, pages[1], re.S)[1])
            self.assertEqual(sum(name.endswith('mermaid-12.3.0.min.js') for name in package.namelist()), 1)
            self.assertIn('assets/viewers/class-diagrams/class-diagram-layout.js', package.namelist())
            self.assertFalse(any(name.endswith(('.md', 'sequences.json', 'source-map.json'))
                                 for name in package.namelist()))
            for page in pages:
                self.assertIn('src="assets/shared/mermaid-12.3.0/mermaid-12.3.0.min.js"', page)
                self.assertNotIn('href="source.md"', page)
                self.assertNotIn('阅读 Markdown 源文件', page)
                self.assertNotIn('阅读完整指南', page)
            flow_page = package.read('flowcharts.html').decode()
        self.assertEqual(scenes[0]['messages'][0]['links'][0]['method'], 'run(input)')
        self.assertIn('reason', scenes[0]['participants']['A'])
        self.assertIn('"1:Start": {"className": "example.Worker", "line": 24}', flow_page)
        (self.output / 'flowcharts.html').unlink()
        result = self.cli('check', self.output, '--static-only')
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertEqual(json.loads(result.stdout)['pages']['flowcharts.html']['error'], 'Viewer missing')

    def test_overwrite_revises_same_bundle_and_keeps_mapping_after_title_change(self):
        first = self.render('--static-only', '--zip')
        self.assertEqual(first.returncode, 0, first.stdout)
        self.source.write_text(MARKDOWN.replace('附件流程', '附件投递流程'), encoding='utf-8')
        rejected = self.render('--static-only', '--zip')
        self.assertIn('--overwrite', rejected.stdout)
        updated = self.render('--static-only', '--zip', '--overwrite')
        self.assertEqual(updated.returncode, 0, updated.stdout + updated.stderr)
        with ZipFile(self.output / 'diagrams.zip') as archive:
            self.assertIn('附件投递流程', archive.read('flowcharts.html').decode())
            self.assertIn('"1:Start"', archive.read('flowcharts.html').decode())

    def test_overwrite_preserves_previous_delivery_on_failed_check(self):
        first = self.render('--static-only', '--zip')
        self.assertEqual(first.returncode, 0, first.stdout)
        archive = self.output / 'diagrams.zip'
        contents = archive.read_bytes()
        failed = self.render('--browser', self.root / 'missing-browser', '--require-browser', '--overwrite')
        self.assertEqual(failed.returncode, 1, failed.stdout)
        self.assertEqual(archive.read_bytes(), contents)

    def test_overwrite_protects_modified_portable_viewer(self):
        result = self.render('--static-only', '--zip')
        self.assertEqual(result.returncode, 0, result.stdout)
        page = self.output / 'class-diagrams.html'
        edited = page.read_bytes() + b'\n<!-- Keep this edit -->'
        page.write_bytes(edited)
        result = self.render('--static-only', '--zip', '--overwrite')
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn('Generated file was modified', result.stdout)
        self.assertEqual(page.read_bytes(), edited)

    def test_project_check_rejects_broken_and_missing_index_links(self):
        (self.root / '.git').touch()
        result = subprocess.run([sys.executable, COMMAND, 'render', self.source, '--static-only'],
                                cwd=self.root, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout)
        theme = Path(json.loads(result.stdout)['output'])
        index = theme.parent / 'index.html'
        before = index.read_text(encoding='utf-8')
        self.assertIn('/class-diagrams.html', before)
        index.write_text(before.replace('/class-diagrams.html', '/missing.html'), encoding='utf-8')
        result = self.cli('check', theme, '--static-only')
        self.assertEqual(result.returncode, 1, result.stdout)
        issues = json.loads(result.stdout)['indexMissingResources']
        self.assertTrue(any(issue.endswith('/missing.html') for issue in issues))
        self.assertIn(f'Missing index link: {theme.name}/class-diagrams.html', issues)

    def test_overwrite_protects_user_files(self):
        self.assertEqual(self.render('--static-only').returncode, 0)
        notes = self.output / '笔记.md'
        notes.write_text('手写笔记', encoding='utf-8')
        result = self.render('--static-only', '--overwrite')
        self.assertIn(notes.name, result.stdout)
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertEqual(notes.read_text(encoding='utf-8'), '手写笔记')

    def test_browser_unavailable_keeps_static_results_in_default_mode(self):
        result = self.render('--browser', self.root / 'missing-browser')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report['pages']['class-diagrams.html']['status'], 'browser_unavailable')
        self.assertEqual(report['browserFailure']['page'], 'class-diagrams.html')
        self.assertEqual(report['pages']['sequence-diagrams.html']['static'], 'passed')

    def test_required_browser_failure_leaves_no_partial_bundle(self):
        result = self.render('--browser', self.root / 'missing-browser', '--require-browser')
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertFalse(self.output.exists())

    def test_unknown_flowchart_id_is_rejected_before_publish(self):
        data = json.loads(self.mapping.read_text(encoding='utf-8'))
        data['flowcharts']['export-flow']['Typo'] = data['flowcharts']['export-flow'].pop('Start')
        self.mapping.write_text(json.dumps(data), encoding='utf-8')
        result = self.render('--static-only')
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("unknown graph node 'Typo'", json.loads(result.stdout)['error'])
        self.assertFalse(self.output.exists())

    def test_reports_independent_mapping_errors_in_one_attempt(self):
        data = json.loads(self.mapping.read_text(encoding='utf-8'))
        del data['symbols']['Worker']['methods']['run(input)']
        nodes = data['flowcharts']['export-flow']
        nodes['Typo'] = nodes.pop('Start')
        self.mapping.write_text(json.dumps(data), encoding='utf-8')
        result = self.render('--static-only')
        self.assertEqual(result.returncode, 1, result.stdout)
        report = json.loads(result.stdout)
        self.assertEqual(report['phase'], 'generate')
        self.assertEqual(set(report['errors']), {'class-diagrams', 'sequence-diagrams', 'flowcharts'})
        self.assertIn('run(input)', report['errors']['class-diagrams'])
        self.assertIn('run(input)', report['errors']['sequence-diagrams'])
        self.assertIn("unknown graph node 'Typo'", report['errors']['flowcharts'])
        self.assertFalse(self.output.exists())

    def test_quoted_label_is_not_a_node_id(self):
        source = ('# 流程\n' + FENCE + 'mermaid\nflowchart TB\n'
                  '  %% source-map: {"Typo":{"className":"demo.Worker","line":8}}\n'
                  '  Start(["Typo"]) --> Done\n' + FENCE + '\n')
        self.source.write_text(source, encoding='utf-8')
        with self.assertRaisesRegex(ValueError, r'line 4: unknown graph node'):
            render_diagrams.generate(self.source, self.root / 'flow.html', require_source_links=True)


if __name__ == '__main__':
    unittest.main()
