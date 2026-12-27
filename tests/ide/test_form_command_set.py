"""Command set restrictions on managed form controls."""

import unittest
from test_form_kind_changes import KindChanges as _Base, field, prop


class CommandSet(unittest.TestCase):
    setUp = _Base.setUp
    form = _Base.form
    apply = _Base.apply
    reject = _Base.reject

    def test_standard_commands(self):
        doc = self.form('<Table name="Items" id="1"><DataPath>Rows</DataPath></Table>'
                        '<PDFDocumentField name="PDF" id="2"/>', field("Rows", "v8:ValueTable"))
        self.assertIn("Add", prop(doc, "Items", "CommandSet")["choices"])
        self.assertEqual(prop(doc, "PDF", "CommandSet")["choices"], ["Print"])
        for excluded in (["Save"], ["Print", "Print"], ["print"], [False], [[]], "Print"):
            self.reject(dict(changeCommandSet=dict(name="PDF", excluded=excluded)))
        steps = [dict(changeCommandSet=dict(name="Items", excluded=["Add"])),
                 dict(changeCommandSet=dict(name="PDF", excluded=["Print"]))]
        self.reject(*steps, dict(changeKind=dict(name="PDF", kind="InputField")))
        doc = self.apply(*steps, preview=True)
        self.assertEqual(prop(doc, "Items", "CommandSet")["value"], '["Add"]')
        self.assertEqual(self.file.read_bytes(), self.raw)
        self.apply(*steps, dict(changeCommandSet=dict(name="PDF", excluded=[])))
        self.assertEqual(self.file.read_bytes().count(b"<CommandSet>"), 1)
        self.assertIn(b"<ExcludedCommand>Add</ExcludedCommand>", self.file.read_bytes())

    def test_reject_complex_or_unknown(self):
        for content in ("<Other/>", "<ExcludedCommand>Invalid</ExcludedCommand>", "<!--keep-->", "text"):
            doc = self.form(f'<PDFDocumentField name="Doc" id="1"><CommandSet>{content}</CommandSet></PDFDocumentField>')
            self.assertEqual(prop(doc, "Doc", "CommandSet")["kind"], "readonly")
            self.reject(dict(changeCommandSet=dict(name="Doc", excluded=[])))


del _Base
