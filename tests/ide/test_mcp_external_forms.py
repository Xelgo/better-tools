"""Проверки MCP для внешних объектов и их управляемых форм."""

from unittest.mock import patch

from test_mcp_modules import McpArea
from test_mcp_extension import PURPOSE, configuration
from test_mcp_reference import help_file
from check_forms import name
from project_setup import create_external_folder
from storage import workspace_scope


class ExternalObjects(McpArea):
    def setUp(self):
        super().setUp()
        # Здесь проверяем XML. Фоновая сборка может занять платформу до подключения следующего проекта.
        self.enterContext(patch.object(self.ws.platform, "enqueue_build", return_value=None))
        self.shared = self.folder / name()
        self.report, self.processor, self.form = name(), name(), name()
        with workspace_scope(self.ws):
            create_external_folder(self.shared, "8.3.27.2130")
        self.attach("externalFolder", self.shared)
        with patch.object(self.ws.platform, "version_folder", return_value=self.ws.runtime):
            for kind, member in (("report", self.report), ("processor", self.processor)):
                self.ok("create_external_member", self.shared.name, kind=kind, name=member)
        self.paths = {
            self.processor: f"ExternalDataProcessor.{self.processor}.Form.{self.form}",
            self.report: f"ExternalReport.{self.report}.Form.{self.form}",
        }
        for member, path in self.paths.items():
            self.ok("create_metadata", member, fqn=path, setAsDefault=True)

    def ok(self, tool, project, **args):
        reply = self.ask(tool, project, **args)
        self.assertFalse({"error", "refused"} & reply.keys(), reply)
        return reply

    def snapshot(self, member, project=None):
        return self.ok("get_form_layout_snapshot", project or member, formPath=self.paths[member])


class ExternalMetadata(ExternalObjects):
    def test_extension_only_reference(self):
        base, extension = self.folder / name(), self.folder / name()
        configuration(base, base.name)
        owner = self.attach("configuration", base)
        configuration(extension, extension.name, PURPOSE)
        self.attach("extension", extension, owner=owner)
        self.ok("create_metadata", extension.name, fqn="Catalog.Инструменты")
        field = self.paths[self.processor].partition(".Form.")[0] + ".Attribute." + name()

        def create(reference):
            return self.ask("create_metadata", self.processor, fqn=field, properties=[dict(name="type", value=reference)])

        generic = "Выберите существующий объект для ссылки"
        reference = "CatalogRef.Инструменты"
        self.assertEqual(create(reference)["error"], generic)
        folder = next(p for p in self.ws.state["projects"] if p["kind"] == "externalFolder")
        other = self.folder / name()
        configuration(other, other.name)
        self.attach("externalFolder", self.shared, id=folder["id"], owner=self.attach("configuration", other))
        self.assertEqual(create(reference)["error"], generic)
        self.attach("externalFolder", self.shared, id=folder["id"], owner=owner)
        self.assertEqual(create("CatalogRef.НетТакого")["error"], generic)
        self.assertEqual(create("DocumentRef.Инструменты")["error"], generic)
        reason = "Есть только в расширении: Инструменты. 1С не принимает такие типы во внешних отчётах и обработках."
        with self.subTest("metadata"):
            self.assertEqual(create(reference)["error"], reason)
        with self.subTest("form"):
            reply = self.ask("add_form_element", self.shared.name, formPath=self.paths[self.report],
                             revision=self.snapshot(self.report)["revision"], kind="Attribute", name=name(), type=reference)
            self.assertEqual(reply["error"], reason)
        self.ok("create_metadata", base.name, fqn="Catalog.Товары")
        self.assertIn("revision", create("CatalogRef.Товары"))

    def test_platform_help_without_main_configuration(self):
        extension = self.folder / name()
        configuration(extension, extension.name, PURPOSE)
        self.attach("extension", extension)
        latest, selected = "8.5.1.1664", "8.3.27.2130"
        versions = {v: self.folder / v for v in (latest, selected)}
        for folder in versions.values():
            folder.mkdir()
            (folder / "shcntx_ru.hbk").write_bytes(help_file())
        with patch.object(self.ws.platform, "versions", versions):
            query = dict(query="Таблица.Добавить")
            for project in (self.report, self.processor, self.shared.name, extension.name):
                default = self.ok("get_syntax_help", project, **query)
                self.assertEqual(default["version"], latest if project == extension.name else selected)
                override = self.ok("get_syntax_help", project, version=latest, **query)
                self.assertEqual(override["version"], latest)
            self.assertIn("projectName", self.ask("get_syntax_help", name(), **query)["error"])

    def test_batch_and_attribute_removal(self):
        for member, path in self.paths.items():
            with self.subTest(member=member):
                owner = path.partition(".Form.")[0]
                field = owner + ".Attribute." + name()
                title = name()
                create = dict(action="create", fqn=field, properties=[dict(name="type", value="String(20)")])
                modify = dict(action="modify", fqn=owner, properties=[dict(name="Synonym", value=title)])
                result = self.ok("apply_metadata_changes", member, operations=[create, modify])
                self.assertEqual([item["fqn"] for item in result["completed"]], [field, owner])
                doc, attribute = self.ok("get_metadata_details", member, objectFqns=[owner, field])["objects"]
                self.assertEqual(doc["properties"]["Synonym"], title)
                self.assertEqual(attribute["fqn"], field)
                review = self.ok("review_attribute_removal", member, fqn=field)
                proof = dict(fqn=field, revision=review["revision"], reviewToken=review["reviewToken"])
                self.assertTrue(self.ask("remove_object_attribute", member, **proof).keys() & {"error", "refused"})
                other = self.processor if member == self.report else self.report
                self.assertIn("error", self.ask("remove_object_attribute", other, confirmed=True, **proof))
                stale = dict(proof, reviewToken="old")
                self.assertIn("error", self.ask("remove_object_attribute", member, confirmed=True, **stale))
                self.ok("remove_object_attribute", member, confirmed=True, **proof)
                updated, = self.ok("get_metadata_details", member, objectFqns=[owner])["objects"]
                self.assertNotIn(field.split(".")[-1], [row["name"] for row in updated["children"]])
                self.assertFalse((self.shared / member / ".metadata").exists())
                self.assertFalse((self.shared / member / ".build").exists())

    def test_batch_stops_at_wrong_owner(self):
        owner = self.paths[self.processor].partition(".Form.")[0]
        other = self.paths[self.report].partition(".Form.")[0]
        title = name()
        change = dict(action="modify", fqn=owner, properties=[dict(name="Synonym", value=title)])
        steps = [change, dict(change, fqn=other), dict(change, properties=[dict(name="Synonym", value=name())])]
        self.assertIn("Выполнено: 1", self.ask("apply_metadata_changes", self.processor, operations=steps)["error"])
        for member, address in ((self.processor, owner), (self.report, other)):
            doc, = self.ok("get_metadata_details", member, objectFqns=[address])["objects"]
            self.assertEqual(doc["properties"]["Synonym"] == title, member == self.processor)

    def test_template_hints(self):
        fqn = self.paths[self.report].partition(".Form.")[0] + ".Template." + name()
        schema = dict(fqn=fqn, properties=[dict(name="TemplateType", value="DataCompositionSchema")])
        self.assertNotIn("create_external_report_dcs", self.ask("create_metadata", self.processor, **schema)["error"])
        processor = self.paths[self.processor].partition(".Form.")[0]
        wrong = dict(schema, fqn=processor + ".Template." + name())
        self.assertIn("выберите внешний отчёт", self.ask("create_metadata", self.processor, **wrong)["error"])
        self.assertIn("create_external_report_dcs", self.ask("create_metadata", self.report, **schema)["error"])
        self.ok("create_external_report_dcs", self.report, fqn=fqn)
        message = self.ask("create_metadata", self.report, **schema)["error"]
        self.assertNotIn("create_external_report_dcs", message)
        self.assertIn("read_dcs", message)
        self.ok("read_dcs", self.report, fqn=fqn)
        for member, path in self.paths.items():
            sheet = path.partition(".Form.")[0] + ".Template." + name()
            for template in ("TextDocument", "HTMLDocument"):
                reason = self.ask("create_metadata", member, fqn=sheet,
                                  properties=[dict(name="TemplateType", value=template)])["error"]
                self.assertIn("SpreadsheetDocument", reason)
            self.ok("create_metadata", member, fqn=sheet,
                    properties=[dict(name="TemplateType", value="SpreadsheetDocument")])
            doc, = self.ok("get_metadata_details", member, objectFqns=[sheet])["objects"]
            self.assertEqual(doc["properties"]["TemplateType"], "SpreadsheetDocument")
            self.assertIn("IDE", self.ask("read_sheet_template", member, fqn=sheet)["error"])

    def test_project_guidance(self):
        for project in (self.shared.name, self.report, self.processor):
            self.assertIn("list_projects", self.ask("list_subsystems", project)["error"])
            self.assertIn("расширение", self.ask("get_extension_properties", project)["error"])
        for member, path in self.paths.items():
            self.assertIn("метод", self.ask("find_usages", member, fqn=path)["error"])
            sheet = path.partition(".Form.")[0] + ".Template." + name()
            self.assertIn("IDE", self.ask("read_sheet_template", member, fqn=sheet)["error"])
            edit = dict(fqn=sheet, revision="0" * 64, operations=[dict(op="setCell", row=1, column=1,
                                                                         type="Text", value=name())])
            self.assertIn("IDE", self.ask("edit_sheet_template", member, **edit)["error"])
            self.assertIn("get_metadata_details", self.ask("get_metadata_catalog", member)["error"])
        guide, = self.call(("get_tool_guide", dict(toolName="list_modules")))
        self.assertIn("externalFolder", guide["description"])

    def test_debug_project_hint(self):
        for project in (self.shared.name, self.report, self.processor):
            state = self.ok("debug_read", project)
            self.assertFalse(state["connected"])
            self.assertIn("projectName", state["next"])
            self.assertNotIn("F5", state["next"])
            for tool, args in (("debug_control", dict(action="over", stopId="1")),
                               ("debug_breakpoints", dict(action="set", modulePath="Ext/Module.bsl", line=1))):
                self.assertIn("list_projects", self.ask(tool, project, **args)["error"])


class ExternalForms(ExternalObjects):
    def test_main_attribute_without_bindable_paths(self):
        for member, form in self.paths.items():
            with self.subTest(member=member):
                state = self.snapshot(member)
                self.assertEqual(state["mainAttribute"], {
                    "name": "Объект", "types": [f"cfg:{form.split('.')[0]}Object.{member}"],
                })
                self.assertNotIn("Объект", state["dataPaths"])

    def test_events(self):
        for member in self.paths:
            with self.subTest(member=member):
                path = self.paths[member]
                field = name()
                state = self.snapshot(member)
                self.ok("add_form_element", member, formPath=path, revision=state["revision"],
                        kind="Attribute", name=field, type="String(20)")
                added = self.ok("add_form_element", member, formPath=path, dataPath=field,
                                revision=self.snapshot(member)["revision"])
                self.exercise_event(member, "OnCreateAtServer", "server")
                self.exercise_event(member, "OnChange", "client", added["name"])
                self.assertFalse((self.shared / member / ".metadata").exists())
                self.assertFalse((self.shared / member / ".build").exists())

    def exercise_event(self, member, event, generation, field=None):
        state = self.snapshot(member)
        handler = name()
        for project, value, create in ((member, handler, True), (self.shared.name, "", False),
                                       (self.shared.name, handler, False), (member, "", False)):
            args = dict(formPath=self.paths[member], event=event, handler=value,
                        revision=state["revision"], moduleRevision=state["moduleRevision"])
            if field:
                args["elementRef"], = [ref for ref, target in state["eventTargets"].items() if target["name"] == field]
            if create:
                args.update(createHandler=True, generation=generation)
            changed = self.ok("bind_form_event", project, **args)
            fresh = self.snapshot(member, self.shared.name if project == member else member)
            self.assertEqual(changed["revision"], fresh["revision"])
            self.assertEqual(changed["moduleRevision"], fresh["moduleRevision"])
            if not create:
                self.assertEqual(state["moduleRevision"], fresh["moduleRevision"])
            self.assertIn(handler, [m["name"] for m in fresh["methods"]])
            if field:
                target, = [t for t in fresh["eventTargets"].values() if t["name"] == field]
                self.assertEqual(target["handlers"].get(event, ""), value)
            else:
                row, = [e for e in fresh["events"] if e["event"] == event]
                self.assertEqual(row["handler"], value)
            state = fresh

    def test_form_tools(self):
        member = self.processor
        group, other, command = name(), name(), name()
        path = self.paths[member]

        def change(tool, **args):
            return self.ok(tool, member, formPath=path, revision=self.snapshot(member)["revision"], **args)

        state = self.snapshot(member)
        change("bind_form_command", command=command, button=name(), handler=name(), createHandler=True,
               moduleRevision=state["moduleRevision"])
        change("form_command_tooltip", command=command, toolTip="Выполнить")
        self.assertEqual(change("form_command_tooltip", command=command)["toolTip"], "Выполнить")
        change("add_form_element", kind="UsualGroup", name=group)
        copy = change("copy_form_group", element=group)
        ref = copy["ref"]
        review = change("rename_form_group", elementRef=ref, newName=other)
        change("rename_form_group", elementRef=ref, newName=other, selected=[], reviewRevision=review["reviewRevision"])
        change("move_form_element", element=other, target=group, position="before")
        children = self.snapshot(member)["children"]
        self.assertEqual([n["name"] for n in children if n["kind"] == "UsualGroup"], [other, group])
        refs = [next(n["ref"] for n in children if n["name"] == other)]
        change("form_element_properties", refs=refs, changes=[dict(name="Visible", value=False)])
        props = change("form_element_properties", refs=refs)["properties"]
        self.assertEqual(next(p["value"] for p in props if p["key"] == "Visible"), "false")
        change("remove_form_elements", refs=refs)
        self.assertNotIn(other, [n["name"] for n in self.snapshot(member)["children"]])

    def test_restrictions_and_conflicts(self):
        member = self.processor
        state = self.snapshot(member)
        args = dict(formPath=self.paths[member], revision=state["revision"])
        bind = dict(args, event="OnOpen", handler=name(), createHandler=True, moduleRevision="old")
        for tool, params, hint in (
            ("add_form_fields", dict(args, fields=[name()]), "add_form_element"),
            ("refresh_form", args, "get_form_layout_snapshot"),
            ("bind_form_event", bind, "Модуль формы изменился"),
        ):
            with self.subTest(tool=tool):
                self.assertIn(hint, self.ask(tool, member, **params).get("error", ""))
        wrong = self.paths[member].replace("ExternalDataProcessor", "ExternalReport")
        for project, path in ((member, self.paths[self.report]), (self.shared.name, wrong),
                              (self.shared.name, self.paths[member].replace(member, name()))):
            params = dict(bind, formPath=path, moduleRevision=state["moduleRevision"])
            self.assertIn("error", self.ask("bind_form_event", project, **params))
        self.assertEqual(self.snapshot(member), state)
        self.assertIn("Условное оформление", state.get("hint", ""))
