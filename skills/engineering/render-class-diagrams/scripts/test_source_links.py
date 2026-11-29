#!/usr/bin/env python3
"""Meaningful generator contract checks; independent of the calling repository."""
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('render_diagrams', Path(__file__).with_name('render_diagrams.py'))
renderer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(renderer)

audit_spec = importlib.util.spec_from_file_location('audit_source_map', Path(__file__).with_name('audit_source_map.py'))
auditor = importlib.util.module_from_spec(audit_spec)
audit_spec.loader.exec_module(auditor)


class JvmAuditTest(unittest.TestCase):
    def test_shared_declarations_are_read_once_without_losing_per_map_results(self):
        class_map = {'Worker': {'className': 'example.Worker', 'methods': {
            'send': {'methodName': 'send', 'parameterTypes': ['int']}}}}
        sequence_map = {'diagrams': [], 'symbols': {'Worker': {'className': 'example.Worker', 'methods': {
            'send': {'methodName': 'send', 'parameterTypes': ['long']}}}}}
        declarations = 'public class example.Worker {\n  public void send(int);\n    descriptor: (I)V\n}'
        with patch.object(auditor.subprocess, 'run') as javap:
            javap.return_value.stdout = declarations
            report = auditor.audit_maps([('class.json', class_map), ('sequence.json', sequence_map)], 'libs', 'javap')
            javap.assert_called_once_with(['javap', '-s', '-p', '-classpath', 'libs', 'example.Worker'],
                                          text=True, capture_output=True, timeout=120)
        self.assertEqual(report['total'], 4)
        self.assertEqual(report['verified'], 3)
        self.assertEqual([(row['sourceMap'], row['status']) for row in report['results']], [
            ('class.json', 'verified'), ('class.json', 'verified'),
            ('sequence.json', 'verified'), ('sequence.json', 'missing'),
        ])


class SourceLinksTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.source = self.root / 'diagram.md'
        self.source.write_text('# Example\n\n```mermaid\nclassDiagram\n class Worker {\n +call(request) Result\n }\n```\n')
        self.mapping = self.root / 'symbols.json'
        self.data = {'Worker': {'className': 'example.Worker', 'methods': {'call(request)': {
            'methodName': 'call', 'parameterTypes': ['example.Request']}}}}

    def tearDown(self):
        self.temp.cleanup()

    def generate(self):
        self.mapping.write_text(json.dumps(self.data))
        return renderer.generate(self.source, self.root / 'out.html', source_map=self.mapping, require_source_links=True)

    def test_symbols_need_no_sources_and_preserve_exact_targets(self):
        self.assertEqual(self.generate(), 1)
        page = (self.root / 'out.html').read_text()
        self.assertIn('example.Request', page)
        self.assertFalse((self.root / 'assets/viewers/out/sources').exists())
        self.assertFalse((self.root / 'assets/viewers/out/source.md').exists())

    def test_missing_method_fails_before_creating_output(self):
        self.data['Worker']['methods'] = {}
        with self.assertRaisesRegex(ValueError, 'Missing source links'):
            self.generate()
        self.assertFalse((self.root / 'out.html').exists())

    def test_overwrite_cannot_replace_input_mapping(self):
        for name in ('symbols.json', 'symbols.html'):
            with self.subTest(name=name):
                mapping = self.root / name
                original = json.dumps(self.data).encode()
                mapping.write_bytes(original)
                with self.assertRaisesRegex(ValueError, r'\.html output|differ from the source map'):
                    renderer.generate(self.source, mapping, source_map=mapping, overwrite=True)
                self.assertEqual(mapping.read_bytes(), original)

    def test_relationship_endpoints_and_displayed_generic_signatures(self):
        self.source.write_text(
            '```mermaid\nclassDiagram\nclass Worker["Order Worker"] {\n'
            '+call(List~Request~ requests)\n}\nWorker "1" --> "*" Result : produces\n```\n')
        methods = self.data['Worker']['methods']
        methods['call(List<Request> requests)'] = methods.pop('call(request)')
        with self.assertRaisesRegex(ValueError, 'Missing source links: Result'):
            self.generate()
        self.data['Result'] = {'className': 'example.Result'}
        self.assertEqual(self.generate(), 1)

    def test_inline_method_requires_the_same_mapping_as_a_block_member(self):
        self.source.write_text('```mermaid\nclassDiagram\n class Worker\n Worker : +call(request) Result\n```\n')
        target = self.data['Worker']['methods'].pop('call(request)')
        with self.assertRaisesRegex(ValueError, r'Missing source links: Worker\.call\(request\)'):
            self.generate()
        self.assertFalse((self.root / 'out.html').exists())

        self.data['Worker']['methods']['call(request)'] = target
        self.assertEqual(self.generate(), 1)
        self.assertIn('example.Request', (self.root / 'out.html').read_text())

    def test_shortened_parameters_rejected(self):
        self.data['Worker']['methods']['call(request)']['parameterTypes'] = ['...']
        with self.assertRaisesRegex(ValueError, 'parameterTypes'):
            self.generate()

    def test_legacy_missing_file_is_not_a_valid_fallback(self):
        self.data = {'Worker': {'file': 'missing.java', 'line': 2}}
        with self.assertRaises(OSError):
            self.generate()

    def test_declaring_class_override_preserved(self):
        self.data['Worker']['methods']['call(request)']['className'] = 'example.Contract'
        self.generate()
        self.assertIn('example.Contract', (self.root / 'out.html').read_text())

    def test_overwriting_with_a_plain_diagram_removes_copied_source(self):
        self.source.write_text('```mermaid\nclassDiagram\n class Worker\n```\n')
        java = self.root / 'Worker.java'
        java.write_text('class Worker {}\n')
        self.data = {'Worker': {'file': java.name, 'line': 1}}
        self.generate()
        assets = self.root / 'assets/viewers/out'
        self.assertEqual(len(list((assets / 'sources').glob('*Worker.java'))), 1)
        notes = assets.parent / 'notes.md'
        notes.write_text('Keep this file.\n')

        renderer.generate(self.source, self.root / 'out.html', overwrite=True)

        self.assertFalse((assets / 'sources').exists())
        self.assertNotIn('Worker.java', (self.root / 'out.html').read_text())
        self.assertFalse((assets / 'source.md').exists())
        self.assertEqual(notes.read_text(), 'Keep this file.\n')

    def test_failed_overwrite_preserves_previous_resources(self):
        self.generate()
        assets = self.root / 'assets/viewers/out'
        sentinel = assets / 'previous.txt'
        sentinel.write_text('previous')
        output = self.root / 'out.html'
        output.unlink()
        output.mkdir()
        self.source.write_text(self.source.read_text().replace('Example', 'Changed'))

        with self.assertRaises(OSError):
            renderer.generate(self.source, output, overwrite=True)

        self.assertEqual(sentinel.read_text(), 'previous')
        self.assertTrue(output.is_dir())
        self.assertEqual(list(assets.parent.iterdir()), [assets])


def load_tests(loader, tests, pattern):
    tests.addTests(loader.discover(str(Path(__file__).resolve().parents[1] / 'tests')))
    return tests


if __name__ == '__main__':
    unittest.main()
