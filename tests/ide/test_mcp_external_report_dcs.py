"""Create, publish and edit the first external report schema on disposable sources."""

from contextlib import contextmanager
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from check_metadata_scenarios import APP, MCP
from app import Conflict, Dump, Workspace, revision
import creation
from metadata import xml
from project_setup import create_external_folder
from storage import runtime, workspace_scope


REPORT = 'ОстаткиИнструментов'
TEMPLATE = 'ОсновнаяСхемаКомпоновкиДанных'
FQN = f'ExternalReport.{REPORT}.Template.{TEMPLATE}'
QUERY = 'ВЫБРАТЬ 42 КАК Значение'
ARGS = dict(projectName=REPORT, fqn=FQN)
STDIO = shutil.which('node') and (APP.parents[2] / 'node_modules/@modelcontextprotocol/server/package.json').is_file()


class ExternalReportDcs(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory(ignore_cleanup_errors=True))).resolve()
        self.area = self.root / 'Workspace'
        self.area.mkdir()
        self.sources = self.root / 'External'
        self.report = self.sources / REPORT / (REPORT + '.xml')
        self.template = self.report.with_suffix('') / 'Templates' / TEMPLATE
        self.schema = self.template / 'Ext/Template.xml'
        self.env = dict(os.environ, ZCODE_DATA_BASE_DIR=str(self.root / 'profile'), ONEC_NO_LSP='1')
        self.enterContext(patch.dict(os.environ, self.env))
        with self.workspace(self.area) as ws, workspace_scope(ws):
            create_external_folder(self.sources, '8.3.27.2130')
            self.change(ws, op='project', kind='externalFolder', path=str(self.sources))
            group = ws.state['projects'][0]['id']
            # The source wizard checks a version folder even for XML-only creation.
            with patch.object(ws.platform, 'version_folder', return_value=ws.runtime):
                self.change(ws, op='newExternalMember', id=group, kind='report', name=REPORT)
                self.change(ws, op='newExternalMember', id=group, kind='processor', name='Загрузка')
            self.project = ws.state['projects'][1]['id']

    @contextmanager
    def workspace(self, folder):
        ws = Workspace(Dump(folder))
        try:
            yield ws
        finally:
            ws.close()

    @staticmethod
    def change(ws, **body):
        ws.change(dict(body, revision=ws.state['revision']))

    @contextmanager
    def mcp(self, folder):
        with subprocess.Popen(['node', APP / 'mcp.mjs', folder], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              encoding='utf8', env=self.env) as proc:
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

    def refused(self, mcp, tool, expected, **overrides):
        reply = mcp.request('tools/call', dict(name=tool, arguments=dict(ARGS, **overrides)))
        self.assertTrue(reply.get('isError'), reply)
        self.assertIn(expected, reply['content'][0]['text'])

    @unittest.skipUnless(STDIO, 'The stdio integration test needs the desktop MCP SDK')
    def test_first_schema_then_edit_and_reopen(self):
        original = self.report.read_bytes()
        module = self.report.with_suffix('') / 'Ext/ObjectModule.bsl'
        module_before = module.read_bytes()
        other = self.sources / 'Загрузка/Загрузка.xml'
        other_before = other.read_bytes()
        with self.mcp(self.area) as mcp:
            guide = mcp.call('get_tool_guide', toolName='create_external_report_dcs')
            self.assertIn('ownerRevision', guide['schema']['properties'])
            self.refused(mcp, 'read_dcs', 'Макет не найден')
            self.refused(mcp, 'create_metadata', 'create_external_report_dcs',
                         properties=[dict(name='TemplateType', value='DataCompositionSchema')])
            self.refused(mcp, 'create_external_report_dcs', 'нет отчёта', projectName='Загрузка')
            self.refused(mcp, 'create_external_report_dcs', 'Описание внешнего отчёта изменилось', ownerRevision='0' * 64)
            self.assertEqual(self.report.read_bytes(), original)
            self.template.parent.mkdir()
            orphan = self.template.with_suffix('.xml')
            orphan.write_bytes(b'<untouched/>')
            self.refused(mcp, 'create_external_report_dcs', 'уже существует')
            self.assertEqual(orphan.read_bytes(), b'<untouched/>')
            self.assertEqual(self.report.read_bytes(), original)
            orphan.unlink()

            saved = mcp.call('create_external_report_dcs', **ARGS, ownerRevision=revision(original))
            owner_bytes = self.report.read_bytes()
            owner = xml(owner_bytes)[0]
            self.assertEqual(saved['ownerRevision'], revision(owner_bytes))
            self.assertEqual(owner.findtext('Properties/MainDataCompositionSchema'), FQN)
            self.assertEqual([el.text for el in owner.findall('ChildObjects/Template')], [TEMPLATE])
            self.assertEqual(xml(self.template.with_suffix('.xml'))[0].findtext('Properties/TemplateType'),
                             'DataCompositionSchema')
            current = mcp.call('read_dcs', **ARGS)
            self.assertEqual(saved['revision'], current['revision'])
            dataset = next(item['id'] for item in current['items'] if item.get('kind') == 'DataSetQuery')
            before = self.schema.read_bytes()
            self.refused(mcp, 'create_external_report_dcs', 'уже назначена', fqn=FQN.rsplit('.', 1)[0] + '.Другая')
            self.refused(mcp, 'create_external_report_dcs', 'уже назначена')
            self.assertEqual(self.schema.read_bytes(), before)
            self.assertEqual(self.report.read_bytes(), owner_bytes)
        # Test direct opening with an independent copy outside the shared external folder.
        direct_root = self.root / 'Direct'
        direct_root.mkdir()
        direct_report = direct_root / self.report.name
        shutil.copy2(self.report, direct_report)
        shutil.copytree(self.report.with_suffix(''), direct_report.with_suffix(''))
        direct_schema = direct_root / self.schema.relative_to(self.report.parent)
        with self.workspace(direct_root) as direct:
            self.change(direct, op='project', kind='external', path=str(direct_report))
        with self.mcp(direct_root) as mcp:
            self.assertEqual(mcp.call('read_dcs', **ARGS)['revision'], current['revision'])
            operation = dict(op='set', id=dataset, prop='query', value=QUERY)
            changed = mcp.call('edit_dcs', **ARGS, revision=current['revision'], operations=[operation])
            self.assertTrue(changed['changed'])
            self.assertEqual(changed['queries'][0]['syntax'], 'ok')
            after = direct_schema.read_bytes()
            self.refused(mcp, 'edit_dcs', 'Схема изменена', revision=current['revision'], operations=[operation])
            self.assertEqual(direct_schema.read_bytes(), after)
        with self.mcp(direct_root) as mcp:
            opened = mcp.call('read_dcs', **ARGS, id=dataset, prop='query')
            self.assertEqual(opened['revision'], changed['revision'])
            self.assertEqual(opened['text'], QUERY)
        self.assertEqual(self.report.read_bytes(), owner_bytes)
        self.assertEqual(self.schema.read_bytes(), before)
        self.assertEqual(direct_report.read_bytes(), owner_bytes)
        self.assertEqual(other.read_bytes(), other_before)
        self.assertEqual(module.read_bytes(), module_before)
        self.assertFalse((self.sources / '.build').exists())
        self.assertFalse((self.sources / '.metadata').exists())
        self.assertFalse(list((runtime(self.area) / 'tmp').glob('bt-create-*')))

    def test_publication_keeps_concurrent_owner_change(self):
        original = self.report.read_bytes().replace(b'</Properties>', b'<MainDataCompositionSchema/></Properties>', 1)
        self.report.write_bytes(original)
        changed = original.replace(b'<Comment></Comment>', b'<Comment>parallel</Comment>')
        self.assertNotEqual(original, changed)
        replace = creation.replace_checked

        def concurrent_update(source, target, verify, release):
            self.assertTrue(self.schema.is_file())
            self.report.write_bytes(changed)
            replace(source, target, verify, release)

        with self.workspace(self.area) as ws, workspace_scope(ws):
            dump, rel, _ = ws.resolve(f'@{self.project}/{self.report.name}')
            body = dict(path=rel, name=TEMPLATE, externalMainDcs=True, revision=revision(original))
            with patch.object(creation, 'replace_checked', side_effect=concurrent_update):
                with self.assertRaisesRegex(Conflict, 'Описание внешнего отчёта изменилось'):
                    creation.create(dump, body, Conflict, external_main_dcs=True)
            self.assertFalse(self.template.parent.exists())
            self.assertEqual(self.report.read_bytes(), changed)
            self.assertFalse(list((ws.runtime / 'tmp').glob('bt-create-*')))
            creation.create(dump, dict(body, revision=revision(changed)), Conflict, external_main_dcs=True)
            owner = xml(self.report)[0]
            self.assertEqual([node.text for node in owner.findall('Properties/MainDataCompositionSchema')], [FQN])
            self.assertEqual(owner.findtext('Properties/Comment'), 'parallel')
