"""Spreadsheet document edits on a disposable project, through the real MCP stdio transport."""

from contextlib import contextmanager
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from check_metadata_scenarios import APP, MCP
from app import Dump, Workspace, revision, save
import creation
from designer_xml import ext_xml
from metadata import xml
import spreadsheet
from storage import runtime, workspace_scope
from test_mcp_extension import support


DOCUMENT = 'Document.ТД_ОперацияПроката'
TEMPLATE = DOCUMENT + '.Template.Печать'
SHEET = 'Documents/ТД_ОперацияПроката/Templates/Печать/Ext/Template.xml'
PRINT = [
    dict(op='setCell', row=1, column=1, type='Text', value='Прокат'),
    dict(op='setCell', row=2, column=1, type='Parameter', value='Товар'),
    dict(op='setCell', row=2, column=2, type='Parameter', value='Сумма', numberFormat='ЧДЦ=2'),
    dict(op='addArea', name='Шапка', row=1),
    dict(op='addArea', name='Строка', row=2),
]


def configuration(root, name, *, addon=False, version='2.20'):
    root.mkdir()
    properties = ('<ConfigurationExtensionPurpose>Customization</ConfigurationExtensionPurpose>'
                  '<NamePrefix>ТД_</NamePrefix>') if addon else ''
    body = (f'<Configuration uuid="{uuid4()}">'
            f'<Properties><Name>{name}</Name>{properties}</Properties><ChildObjects/></Configuration>')
    (root / 'Configuration.xml').write_bytes(ext_xml(
        'MetaDataObject', 'http://v8.1c.ru/8.3/MDClasses', 'app cfg v8 xr xsi', body, version, versioned=True))


def create_print(client, project):
    client.call('create_metadata', projectName=project, fqn=DOCUMENT)
    client.call('create_metadata', projectName=project, fqn=TEMPLATE,
                properties=[dict(name='TemplateType', value='SpreadsheetDocument')])


def seed_sheet(raw):
    # The cell R6C2 shares the original format of R2C2. A later edit must copy it.
    return spreadsheet.patch(raw, {
        '1:1': dict(type='Parameter', value='Сумма', bold=True),
        '5:1': dict(type='Parameter', value='Запас', bold=True),
        'merge:6:2': dict(h=0, w=1),
        'area:new1': dict(name='Служебная', r=6, end=6, c=-1, right=-1, grid=''),
    })


class SheetTemplateReader(unittest.TestCase):
    def test_sheet_save_uses_shared_format_and_checks_the_whole_batch(self):
        with TemporaryDirectory(ignore_cleanup_errors=True) as directory:
            root = Path(directory).resolve()
            source = root / 'Source'
            configuration(source, 'Прокат', version='2.21')
            with patch.dict(os.environ, ZCODE_DATA_BASE_DIR=str(root / 'profile'), ONEC_NO_LSP='1'):
                workspace = Workspace(Dump(source))
                try:
                    self.check_sheet_save(workspace, source)
                finally:
                    workspace.close()

    def check_sheet_save(self, workspace, source):
        with workspace_scope(workspace):
            dump = Dump(source)
            for rel, kind, name in (('Configuration.xml', 'Document', 'ТД_ОперацияПроката'),
                                    ('Documents/ТД_ОперацияПроката.xml', 'Template', 'Печать')):
                creation.create(dump, dict(path=rel, kind=kind, name=name,
                                           revision=revision((source / rel).read_bytes())), ValueError)
            file = source / SHEET
            before = seed_sheet(file.read_bytes())
            file.write_bytes(before)
            body = dict(path=SHEET, revision=revision(before), sheetChanges=PRINT)
            with self.assertRaisesRegex(ValueError, 'Размер листа'):
                save(dump, dict(body, sheetChanges=PRINT + [dict(PRINT[0], row=1000, column=1000)]))
            self.assertEqual(file.read_bytes(), before)
            saved = save(dump, body)
            raw = file.read_bytes()
            sheet = spreadsheet.project(raw)
            self.assertEqual(saved['revision'], revision(raw))
            previous = spreadsheet.project(before)
            self.assertEqual(sheet['rows'][5], previous['rows'][5])
            self.assertEqual(sheet['merges'], previous['merges'])
            fmt = sheet['rows'][1]['cells'][1]['f']
            self.assertEqual(sheet['formats'][fmt]['font'], previous['formats'][1]['font'])
            self.assertEqual(sheet['formats'][fmt]['format'], 'ЧДЦ=2')
            self.assertEqual(xml(raw).findall('format')[fmt - 1].findtext('format/item/lang'), 'ru')
            self.assertEqual(list((runtime(source) / 'tmp').glob('.zcode-*')), [])


@unittest.skipUnless(shutil.which('node') and (APP.parents[2] / 'node_modules/@modelcontextprotocol/server/package.json').is_file(),
                     'The stdio integration test requires the desktop Node dependencies')
class SheetTemplateMcp(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory(ignore_cleanup_errors=True))).resolve()
        self.area = self.root / 'Workspace'
        self.area.mkdir()
        self.main = self.root / 'Учёт'
        self.addon = self.root / 'Прокат'
        configuration(self.main, 'Учёт')
        configuration(self.addon, 'Прокат', addon=True)
        self.env = dict(os.environ, ZCODE_DATA_BASE_DIR=str(self.root / 'profile'), ONEC_NO_LSP='1')
        with patch.dict(os.environ, self.env):
            workspace = Workspace(Dump(self.area))
            try:
                for kind, folder in (('configuration', self.main), ('extension', self.addon)):
                    workspace.change(dict(op='project', kind=kind, owner='main' if kind == 'extension' else '', path=str(folder),
                                          revision=workspace.state['revision']))
            finally:
                workspace.close()

    @contextmanager
    def connect(self, folder):
        with subprocess.Popen(['node', APP / 'mcp.mjs', folder], stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, encoding='utf8', env=self.env) as proc:
            try:
                yield MCP(proc)
            finally:
                proc.stdin.close()
                try:
                    proc.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
                    raise
            self.assertEqual(proc.returncode, 0)

    def read(self, client, **kwargs):
        args = dict(projectName='Прокат', fqn=TEMPLATE)
        args.update(kwargs)
        return client.call('read_sheet_template', **args)

    def edit(self, client, rev, ops):
        return client.call('edit_sheet_template', projectName='Прокат', fqn=TEMPLATE, revision=rev, operations=ops)

    def refused(self, client, tool, message, **kwargs):
        args = dict(projectName='Прокат', fqn=TEMPLATE)
        args.update(kwargs)
        reply = client.request('tools/call', dict(name=tool, arguments=args))
        self.assertTrue(reply.get('isError'), reply)
        self.assertIn(message, reply['content'][0]['text'])

    def test_extension_roundtrip_and_outside_workspace_storage(self):
        main_before = (self.main / 'Configuration.xml').read_bytes()
        file = self.addon / SHEET
        with self.connect(self.area) as mcp:
            create_print(mcp, 'Прокат')
            guide = mcp.call('get_tool_guide', toolName='edit_sheet_template')
            self.assertIn('operations', guide['schema']['properties'])
            before = seed_sheet(file.read_bytes())
            file.write_bytes(before)
            rev = self.read(mcp)['revision']
            saved = self.edit(mcp, rev, PRINT)
            self.assertTrue(saved['changed'])
        with self.connect(self.area) as mcp:
            view = self.read(mcp, areaLimit=2)
            self.assertEqual(view['revision'], saved['revision'])
            self.assertEqual([(c['row'], c['column'], c['value'], c['numberFormat']) for c in view['cells']],
                             [(1, 1, 'Прокат', ''), (2, 1, 'Товар', ''), (2, 2, 'Сумма', 'ЧДЦ=2'), (6, 2, 'Запас', '')])
            self.assertEqual(view['areas']['nextOffset'], 2)
            second = self.read(mcp, areaOffset=2)['areas']
            self.assertIsNone(second['nextOffset'])
            areas = view['areas']['items'] + second['items']
            self.assertEqual({a['name']: a['row'] for a in areas}, {'Шапка': 1, 'Строка': 2, 'Служебная': 7})
            cropped = self.read(mcp, range=dict(row=2, column=2, endRow=2, endColumn=2), textLimit=2)
            self.assertEqual([(c['value'], c['valueLength']) for c in cropped['cells']], [('Су', 5)])
            latest = self.edit(mcp, saved['revision'], [dict(op='renameArea', name='шапка', newName='Заголовок'),
                                                        dict(op='removeArea', name='Служебная')])
            self.assertEqual(self.read(mcp)['revision'], latest['revision'])
            self.assertEqual({a['name'] for a in self.read(mcp)['areas']['items']}, {'Заголовок', 'Строка'})
        self.assertEqual((self.main / 'Configuration.xml').read_bytes(), main_before)
        self.assertFalse((self.addon / '.metadata').exists())
        self.assertFalse((self.addon / '.build').exists())
        self.assertTrue((runtime(self.area) / 'tmp').is_dir())
        self.assertEqual(list((runtime(self.area) / 'tmp').glob('.zcode-*')), [])
        self.assertEqual(spreadsheet.project(file.read_bytes())['rows'][5], spreadsheet.project(before)['rows'][5])

    def test_conflicts_duplicates_and_unsupported_templates(self):
        descriptor = 'CommonTemplates/Закрытый.xml'
        with self.connect(self.area) as mcp:
            create_print(mcp, 'Прокат')
            rev = self.read(mcp)['revision']
            self.edit(mcp, rev, PRINT)
            current = self.read(mcp)['revision']
            file = self.addon / SHEET
            before = file.read_bytes()
            for case, expected, base, ops in (
                ('stale', 'Файл изменён', rev, PRINT),
                ('size', 'Размер листа', current, [PRINT[0], dict(PRINT[1], row=1000, column=1000)]),
                ('duplicate cell', 'Повторная операция', current, [PRINT[0], dict(PRINT[0], value='Другое')]),
                ('duplicate name', 'уникальным', current, [PRINT[0], dict(PRINT[3], name='шапка')]),
                ('reversed range', 'диапазона', current, [PRINT[0], dict(PRINT[4], name='Итог', endRow=1)]),
            ):
                with self.subTest(case):
                    self.refused(mcp, 'edit_sheet_template', expected, revision=base, operations=ops)
                    self.assertEqual(file.read_bytes(), before)
            self.refused(mcp, 'read_sheet_template', 'Сузьте диапазон',
                         range=dict(row=1, column=1, endRow=17, endColumn=16))
            for fqn, kind, message in (('CommonTemplate.Расчёт', 'DataCompositionSchema', 'read_dcs'),
                                       ('CommonTemplate.Текст', 'TextDocument', 'SpreadsheetDocument')):
                own = mcp.call('create_metadata', projectName='Прокат', fqn=fqn,
                               properties=[dict(name='TemplateType', value=kind)])['fqn']
                directory = self.addon / 'CommonTemplates' / own.split('.')[-1] / 'Ext'
                contents = {p: p.read_bytes() for p in directory.iterdir()}
                self.refused(mcp, 'read_sheet_template', message, fqn=own)
                self.refused(mcp, 'edit_sheet_template', message, fqn=own, revision=current, operations=PRINT)
                self.assertEqual({p: p.read_bytes() for p in directory.iterdir()}, contents)
            mcp.call('create_metadata', projectName='Учёт', fqn='CommonTemplate.Закрытый')
            support(self.main, descriptor, 0)
            args = dict(projectName='Учёт', fqn='CommonTemplate.Закрытый')
            view = self.read(mcp, **args)
            self.assertFalse(view['editable'])
            self.refused(mcp, 'edit_sheet_template', 'правилам поддержки', **args,
                         revision=view['revision'], operations=PRINT)

    def test_sparse_growth_and_area_persist_after_restart(self):
        file = self.addon / SHEET
        with self.connect(self.area) as mcp:
            create_print(mcp, 'Прокат')
            file.write_bytes(seed_sheet(file.read_bytes()))
            original = file.read_bytes()
            initial = self.read(mcp)
            self.assertEqual((initial['editableRows'], initial['rows'][0]['editableColumns']), (12, 12))
            saved = self.edit(mcp, initial['revision'], [
                dict(op='setCell', row=20, column=15, type='Text', value='Итог'),
                dict(op='addArea', name='Итоги', row=20, endRow=24, column=15, endColumn=18),
            ])
            self.assertTrue(saved['changed'])
            written = file.read_bytes()
            source_row = re.search(rb'<rowsItem>\s*<index>5</index>.*?</rowsItem>', original, re.S).group()
            self.assertIn(source_row, written)
            doc = xml(written)
            self.assertEqual((doc.findtext('height'), doc.findtext('vgRows'), doc.findtext('columns/size')),
                             ('24', '24', '18'))
            self.assertEqual(doc.findall('rowsItem')[-1].findtext('index'), '19')
            self.assertEqual(len(doc.findall('rowsItem')), len(xml(original).findall('rowsItem')) + 1)
            remote = self.read(mcp, range=dict(row=20, column=15, endRow=24, endColumn=18))
            self.assertEqual(remote['revision'], saved['revision'])

        with self.connect(self.area) as mcp:
            reopened = self.read(mcp, range=remote['range'])
            self.assertEqual(reopened, remote)
            self.assertEqual([(cell['row'], cell['column'], cell['value']) for cell in reopened['cells']],
                             [(20, 15, 'Итог')])
            area = next(a for a in reopened['areas']['items'] if a['name'] == 'Итоги')
            self.assertEqual((area['row'], area['endRow'], area['column'], area['endColumn']), (20, 24, 15, 18))
            # Each operation fits on its own. Their combined dimensions exceed the limit.
            self.refused(mcp, 'edit_sheet_template', 'Размер листа', revision=saved['revision'], operations=[
                dict(op='setCell', row=200, column=15, type='Text', value='Строка'),
                dict(op='addArea', name='Широкая', column=15, endColumn=1000),
            ])
            self.assertEqual(file.read_bytes(), written)
            self.assertEqual(self.read(mcp)['revision'], saved['revision'])

    def test_direct_open(self):
        with self.connect(self.main) as mcp:
            fqn = 'CommonTemplate.Печать'
            mcp.call('create_metadata', fqn=fqn)
            current = mcp.call('read_sheet_template', fqn=fqn)
            areas = PRINT + [dict(op='addArea', name='Примечания', row=20)]
            mcp.call('edit_sheet_template', fqn=fqn, revision=current['revision'], operations=areas)
            opened = mcp.call('read_sheet_template', fqn=fqn)
            self.assertEqual((opened['areas']['total'], opened['height']), (3, 20))
        self.assertTrue((runtime(self.main) / 'tmp').is_dir())
        self.assertFalse((self.main / '.build').exists())
