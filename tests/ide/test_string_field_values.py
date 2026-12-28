"""Property projection and lossless changes for six managed form fields, issue 386."""

from pathlib import Path
import sys
import unittest
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "ZCode/packages/desktop/one-c"))
from metadata import xml
from properties import inspect_xml, patch_xml


KINDS = ("InputField", "LabelField", "RadioButtonField", "PictureField", "HTMLDocumentField", "TextDocumentField")


class DesignerPalette(unittest.TestCase):
    def test_six_string_views(self):
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
        from check_string_palette import exercise
        with TemporaryDirectory() as tmp:
            exercise(Path(tmp) / "project")


def form(version="2.20", extra=""):
    items = "".join(f'<{kind} name="Field{i}" id="{i}"><DataPath>Text</DataPath><!--keep-->'
                    f'{extra}</{kind}>' for i, kind in enumerate(KINDS, 1))
    return (f'<Form version="{version}">\r\n<ChildItems>{items}</ChildItems><Attributes>'
            '<Attribute name="Text" id="1"><Type><Type>xs:string</Type></Type></Attribute>'
            '<Attribute name="Source" id="2"><Type><Type>xs:string</Type></Type></Attribute>'
            '<Attribute name="List" id="3"><Type><Type>v8:ValueTable</Type></Type></Attribute>'
            '</Attributes></Form>').encode("utf-8-sig")


def fields(raw):
    return {n["kind"]: {p["key"]: p for p in n["props"]} for n in inspect_xml(raw)["nodes"] if n["kind"] in KINDS}


class StringFieldValues(unittest.TestCase):
    def test_period_and_calendar_sizes(self):
        for version in ("2.20", "2.21"):
            raw = (f'<Form version="{version}"><ChildItems><PeriodField name="Period" id="1"/>'
                   '<CalendarField name="Calendar" id="2"/></ChildItems></Form>').encode()
            sizes = {n["kind"]: {p["key"]: (p["default"], p["value"]) for p in n["props"]
                                 if p["key"] in ("Width", "Height")} for n in inspect_xml(raw)["nodes"]}
            self.assertEqual(sizes["PeriodField"], {"Width": ("0", "0"), "Height": ("0", "0")})
            self.assertEqual(sizes["CalendarField"], {"Width": ("16", "16"), "Height": ("9", "9")})

    def test_group_check_box_uses_inverted_xml_flag(self):
        def group_props(data):
            group = next(n for n in inspect_xml(data)["nodes"] if n["kind"] == "UsualGroup")
            return {p["key"]: p for p in group["props"]}

        for version in ("2.20", "2.21"):
            raw = (f'<Form version="{version}"><ChildItems><UsualGroup name="Box" id="1"/>'
                   '</ChildItems></Form>').encode()
            prop = group_props(raw)["EnableContentChange"]
            self.assertEqual((prop["value"], prop["default"]), ("true", "true"))
            changed = patch_xml(raw, {prop["id"]: "false"})
            self.assertEqual(xml(changed).findtext(".//EnableContentChange"), "true")
            prop = group_props(changed)["EnableContentChange"]
            self.assertEqual(prop["value"], "false")
            self.assertIsNone(xml(patch_xml(changed, {prop["id"]: "true"})).find(".//EnableContentChange"))

    def test_display_importance_is_an_attribute(self):
        for version in ("2.20", "2.21"):
            raw = form(version, '<DisplayImportance>Low</DisplayImportance>').replace(
                b'name="Field1"', b'custom=\' DisplayImportance="Low" >\' name="Field1"')
            key = fields(raw)["InputField"]["DisplayImportance"]
            self.assertEqual(key["value"], "Auto")
            self.assertTrue(key["implicit"])
            changed = patch_xml(raw, {key["id"]: "VeryHigh"})
            field = xml(changed).find("ChildItems/InputField")
            self.assertEqual(field.get("DisplayImportance"), "VeryHigh")
            self.assertEqual(field.findtext("DisplayImportance"), "Low")
            current = fields(changed)["InputField"]["DisplayImportance"]
            self.assertFalse(current["implicit"])
            self.assertEqual(current["value"], "VeryHigh")
            self.assertEqual(patch_xml(changed, {current["id"]: "Auto"}), raw)
            with self.assertRaises(ValueError):
                patch_xml(raw, {key["id"]: "Unknown"})

    def test_designer_fields_and_defaults(self):
        for version in ("2.20", "2.21"):
            props = fields(form(version))
            for kind, group in props.items():
                self.assertEqual(group["DefaultItem"]["label"], "Активизировать по умолчанию")
                self.assertEqual(group["GroupVerticalAlign"]["label"], "Вертикальное положение в группе")
                self.assertEqual(group["GroupHorizontalAlign"]["label"], "Горизонтальное положение в группе")
                self.assertEqual(group["Visible"]["value"], "true")
                if kind in ("HTMLDocumentField", "TextDocumentField"):
                    self.assertEqual(group["Width"]["value"], "50")
                    self.assertEqual(group["Height"]["value"], "10")
                    self.assertEqual(group["HorizontalStretch"]["kind"], "bool")
            self.assertEqual(props["InputField"]["Wrap"]["label"], "Автоперенос строк")
            self.assertEqual(props["InputField"]["DropListButton"]["label"], "Кнопка выпадающего списка")
            self.assertEqual(props["PictureField"]["FileDragMode"]["label"], "Способ перетаскивания файлов")
            self.assertEqual(props["LabelField"]["Border"]["value"], "WithoutBorder")
            self.assertEqual(props["PictureField"]["Border"]["value"], "Single")

    def test_choices_pictures_and_reset(self):
        for version in ("2.20", "2.21"):
            raw = form(version)
            props = fields(raw)
            self.assertEqual(set(props["InputField"]["TypeLink"]["choices"]), {"", "Source"})
            self.assertEqual(len(props["PictureField"]["Border"]["choices"]), 9)
            test = [("InputField", "TypeLink", "choice", "Source"),
                    ("InputField", "ChoiceButtonPicture", "picture", "StdPicture.Print"),
                    ("PictureField", "ValuesPicture", "picture", "CommonPicture.Logo"),
                    ("LabelField", "Border", "choice", "Single"),
                    ("PictureField", "Border", "choice", "Double")]
            changed = patch_xml(raw, {props[k][p]["id"]: v for k, p, _, v in test})
            newer = fields(changed)
            for k, p, editor, value in test:
                self.assertEqual((newer[k][p]["kind"], newer[k][p]["value"]), (editor, value))
            self.assertEqual(xml(changed).findtext(".//TypeLink/LinkItem"), "0")
            self.assertEqual(xml(changed).findtext(".//ValuesPicture/Ref"), "CommonPicture.Logo")
            self.assertEqual(xml(changed).findtext(".//ChoiceButtonPicture/Ref"), "StdPicture.Print")
            self.assertIn(b'xsi:type="v8ui:ControlBorderType"', changed)
            self.assertNotIn(b"\n", changed.replace(b"\r\n", b""))
            self.assertEqual(patch_xml(changed, {newer[k][p]["id"]: v for k, p, _, v in test}), changed)
            updated = patch_xml(changed, {newer["InputField"]["ChoiceButtonPicture"]["id"]: "StdPicture.Write"})
            self.assertEqual(xml(updated).findtext(".//ChoiceButtonPicture/Ref"), "StdPicture.Write")
            self.assertEqual(len(xml(updated).findall(".//ChoiceButtonPicture")), 1)
            self.assertIsNone(xml(updated).find(".//Picture"))
            reset = patch_xml(changed, {newer[k][p]["id"]: props[k][p]["value"] for k, p, _, _ in test})
            self.assertEqual(reset.count(b"<!--keep-->"), len(KINDS))
            for k, p, _, _ in test:
                self.assertIsNone(xml(reset).find(f"ChildItems/{k}/{p}"))

    def test_preserve_unsupported_content(self):
        for kind, key, extra in [
            ("PictureField", "Border", '<Border width="2"><style>Double</style></Border>'),
            ("LabelField", "Border", '<Border ref="style:Default"/>'),
            ("InputField", "TypeLink", "<TypeLink><DataPath>Source</DataPath><LinkItem>1</LinkItem></TypeLink>"),
            ("InputField", "TypeLink", "<TypeLink><DataPath>Source</DataPath><!--keep--></TypeLink>"),
            ("InputField", "TypeLink", "<TypeLink><DataPath>Source</DataPath><DataPath>Text</DataPath></TypeLink>"),
            ("InputField", "ChoiceButtonPicture", "<ChoiceButtonPicture><Ref>StdPicture.Print</Ref><!--keep--></ChoiceButtonPicture>"),
            ("PictureField", "ValuesPicture", "<ValuesPicture><Ref>Other.Type</Ref></ValuesPicture>"),
            ("PictureField", "ValuesPicture", "<ValuesPicture><Other/></ValuesPicture>")]:
            raw = form(extra=extra)
            prop = fields(raw)[kind][key]
            self.assertEqual(prop["kind"], "readonly")
            with self.assertRaises(ValueError):
                patch_xml(raw, {prop["id"]: ""})
        raw = form()
        prop = fields(raw)["InputField"]["TypeLink"]
        for path in ("Absent", "Text", "List", "Source</DataPath>"):
            with self.assertRaises(ValueError):
                patch_xml(raw, {prop["id"]: path})


if __name__ == "__main__":
    unittest.main()
