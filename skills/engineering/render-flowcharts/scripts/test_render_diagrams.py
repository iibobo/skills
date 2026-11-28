"""Portable generation and source preservation contracts."""
import importlib.util
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SPEC = importlib.util.spec_from_file_location('flowchart_renderer', Path(__file__).with_name('render_diagrams.py'))
renderer = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(renderer)


class FlowchartRendererTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source = self.root / 'flows.md'
        self.source.write_text((renderer.ASSETS / 'example.md').read_text())
        self.output = self.root / 'output space' / 'flows.html'

    def test_multiple_diagrams_preserve_source_and_ignore_other_types(self):
        markdown = self.source.read_text() + '\n```mermaid\nclassDiagram\n class A\n```\n\n```mermaid\nsequenceDiagram\n A->>B: call\n```\n'
        self.source.write_text(markdown)
        self.assertEqual(renderer.generate(self.source, self.output), 2)
        page = self.output.read_text()
        data = json.loads(re.search(r'id="diagram-data" type="application/json">(.*?)</script>', page, re.S)[1])
        self.assertEqual(data, renderer.extract_diagrams(markdown))
        self.assertEqual((self.output.parent / 'flowcharts/flows.assets/source.md').read_text(), markdown)

    def test_no_diagrams_rejects_before_writing(self):
        self.source.write_text('# Not a flowchart\n```mermaid\nclassDiagram\n class A\n```\n')
        with self.assertRaisesRegex(ValueError, 'No fenced'):
            renderer.generate(self.source, self.output)
        self.assertFalse(self.output.exists())

    def test_cli_reports_all_bad_charts_at_original_markdown_lines_before_writing(self):
        markdown = '''# Guide
```mermaid
sequenceDiagram
 A->>B: call
```

## Export
```mermaid
flowchart TB
  % source-map: {}
  Input([/"Receive"/]) --> Store
```
## Deliver
```mermaid
graph LR
  %% source-map: "Send":{"className":"demo.Worker","line":1}
  A --> Send([/"Send"/])
```
'''
        self.source.write_text(markdown, encoding='utf-8')
        process = subprocess.run(
            [sys.executable, str(SPEC.origin), str(self.source), '--output', str(self.output)],
            capture_output=True, text=True, encoding='utf-8',
        )
        self.assertNotEqual(process.returncode, 0)
        for expected in ('(Export), line 10: use %% source-map:', '(Export), line 11: mixed node shapes',
                         '(Deliver), line 16: invalid JSON', '(Deliver), line 17: mixed node shapes'):
            self.assertIn(expected, process.stderr)
        self.assertFalse(self.output.parent.exists())

    def test_preflight_preserves_valid_shapes_comments_and_multiline_labels(self):
        markdown = '''# Guide
```mermaid
flowchart LR
  %% Example typo: Input([/"Receive"/])
  %% source-map: {"Input":{"className":"demo.Worker","line":1}}
  Input[/"Receive"/] --> End(["Done"])
  Details["`Template example:
  % source-map: {}
`"]
```
'''
        self.source.write_text(markdown, encoding='utf-8')
        self.assertEqual(renderer.generate(self.source, self.output, require_source_links=True), 1)
        self.assertEqual((self.output.parent / 'flowcharts/flows.assets/source.md').read_text(), markdown)

    def test_graph_alias_and_all_directions_preserve_source(self):
        for kind in ('flowchart', 'graph'):
            for direction in ('TB', 'TD', 'BT', 'RL', 'LR'):
                source = f'{kind} {direction}\n A["开始"] --> B["结束"]'
                data = renderer.extract_diagrams(f'```mermaid\n{source}\n```\n')
                self.assertEqual(data[0]['source'], source)

    def test_overwrite_is_explicit(self):
        renderer.generate(self.source, self.output)
        before = self.output.read_bytes()
        with self.assertRaisesRegex(ValueError, 'overwrite'):
            renderer.generate(self.source, self.output, title='Changed')
        self.assertEqual(self.output.read_bytes(), before)
        renderer.generate(self.source, self.output, title='Changed', overwrite=True)
        self.assertIn('<title>Changed</title>', self.output.read_text())

    def test_failed_overwrite_preserves_previous_page_and_resources(self):
        renderer.generate(self.source, self.output)
        assets = self.output.parent / 'flowcharts/flows.assets'
        before = self.output.read_bytes(), (assets / 'source.md').read_bytes()
        self.source.write_text(self.source.read_text() + '\nChanged guide.\n')

        with patch.object(Path, 'replace', side_effect=PermissionError('Cannot replace page')):
            with self.assertRaises(PermissionError):
                renderer.generate(self.source, self.output, title='Changed', overwrite=True)

        self.assertEqual((self.output.read_bytes(), (assets / 'source.md').read_bytes()), before)
        self.assertEqual(list(assets.parent.iterdir()), [assets])
        self.assertCountEqual(self.output.parent.iterdir(), [self.output, assets.parent])

    def test_user_text_cannot_escape_json_or_trigger_template_replacement(self):
        self.source.write_text('# <标题> @@ASSETS@@\n```mermaid\nflowchart TB\n A["</script><script>alert(1)</script>"]\n```\n')
        renderer.generate(self.source, self.output)
        page = self.output.read_text()
        self.assertIn('&lt;标题&gt; @@ASSETS@@', page)
        self.assertNotIn('</script><script>alert(1)</script>', page)
        data = json.loads(re.search(r'id="diagram-data" type="application/json">(.*?)</script>', page, re.S)[1])
        self.assertIn('</script>', data[0]['source'])

    def test_standalone_skill_and_relocated_output(self):
        isolated = self.root / 'standalone'
        shutil.copytree(renderer.SKILL_ROOT, isolated)
        spec = importlib.util.spec_from_file_location('standalone_renderer', isolated / 'scripts/render_diagrams.py')
        standalone = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(standalone)
        standalone.generate(self.source, self.output)
        shutil.rmtree(isolated)
        moved = self.root / 'moved'
        shutil.move(str(self.output.parent), moved)
        self.source.unlink()
        page = (moved / 'flows.html').read_text()
        for link in re.findall(r'(?:src|href)="(flowcharts/flows.assets/[^"]+)"', page):
            self.assertTrue((moved / link).is_file(), link)
        self.assertIn('src="flowcharts/flows.assets/flowchart-edges.js"', page)
        self.assertNotIn(str(renderer.SKILL_ROOT), page)
        self.assertEqual((moved / 'flowcharts/flows.assets/mermaid-12.3.0.min.js').read_bytes(), (renderer.ASSETS / 'mermaid-12.3.0.min.js').read_bytes())

    def test_source_maps_keep_repeated_node_ids_in_their_diagrams(self):
        markdown = '''# 流程

## First
```mermaid
flowchart TB
  %% source-map: {"Check":{"className":"demo.Worker$Nested","line":1}}
  Check{"有效？"} --> Done
```

## Second
```mermaid
flowchart LR
  %% source-map: {"Check":{"className":"demo.Worker","line":22}}
  Check{"完成？"} --> Done
```
'''
        self.source.write_text(markdown, encoding='utf-8')
        self.assertEqual(renderer.generate(self.source, self.output, require_source_links=True), 2)
        page = self.output.read_text(encoding='utf-8')
        data = json.loads(re.search(r'id="source-map" type="application/json">(.*?)</script>', page, re.S)[1])
        self.assertEqual(data, {
            '1:Check': {'className': 'demo.Worker$Nested', 'line': 1},
            '2:Check': {'className': 'demo.Worker', 'line': 22},
        })
        self.assertEqual((self.output.parent / 'flowcharts/flows.assets/source.md').read_text(encoding='utf-8'), markdown)

    def test_required_source_links_reject_missing_or_empty_maps_per_diagram(self):
        for directive in ("", "  %% source-map: {}\n"):
            with self.subTest(directive=directive):
                markdown = ('# 第一张\n```mermaid\nflowchart TB\n'
                            '  %% source-map: {"Check":{"className":"demo.Worker","line":3}}\n'
                            '  Check --> Done\n```\n\n'
                            f'## 第二张\n```mermaid\nflowchart TB\n{directive}  Check --> Done\n```\n')
                self.source.write_text(markdown, encoding='utf-8')
                with self.assertRaisesRegex(ValueError, "source-map in diagram 2"):
                    renderer.generate(self.source, self.output, require_source_links=True)
                self.assertFalse(self.output.exists())

    def test_malformed_source_maps_do_not_write_output(self):
        for invalid in ('[1]', '{"Check":{"className":"demo..Worker","line":22}}',
                        '{"Check":{"className":"demo.Worker","line":true}}',
                        '{"Check":{"className":"demo.Worker","line":1.5}}',
                        '{"Check":{"className":"demo.Worker","line":0}}',
                        '{"Check":{"className":"demo.Worker","line":2147483648}}',
                        '{"Check":{}}', '{broken', '{}\n  %% source-map: {}'):
            with self.subTest(directive=invalid):
                self.source.write_text(f'# 流程\n```mermaid\nflowchart TB\n  %% source-map: {invalid}\n  Check --> Done\n```\n',
                                       encoding='utf-8')
                with self.assertRaisesRegex(ValueError, 'source-map in diagram 1'):
                    renderer.generate(self.source, self.output)
                self.assertFalse(self.output.exists())


def load_tests(loader, tests, pattern):
    tests.addTests(loader.discover(str(Path(__file__).resolve().parents[1] / 'tests')))
    return tests


if __name__ == '__main__':
    unittest.main()
