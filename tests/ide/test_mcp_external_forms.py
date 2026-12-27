"""Edit external managed forms through the same MCP tools as configuration forms."""

from unittest.mock import patch

from test_mcp_modules import McpArea
from check_forms import name
from project_setup import create_external_folder
from storage import workspace_scope


class ExternalForms(McpArea):
    def setUp(self):
        super().setUp()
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
