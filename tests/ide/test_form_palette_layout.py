"""Общая палитра IDE и MCP для двух версий схемы управляемой формы."""

import json
from pathlib import Path
import shutil
import subprocess
import sys
import unittest

IDE = Path(__file__).resolve().parents[2] / "ZCode/packages/desktop/one-c"
sys.path.insert(0, str(IDE))
from form_controls import ELEMENT_TYPES
from xml_schema import form_elements, form_fields

# Передаём в JS только ключи, которые реально есть в данной версии XML.
SCRIPT = """
const fs = require("node:fs");
require("./web/formCommon.js");
const cases = JSON.parse(fs.readFileSync(0, "utf8"));
const result = cases.map(({kind, keys, path, values, column, stored}) => {
  const props = keys.map(key => ({id:key, key, implicit:!stored, value:values[key] ?? ""}));
  const node = {elementType:kind, kind, props, orderGroup:"1", formColumn:column};
  const paths = path ? {[values.DataPath]: path} : {};
  return formPaletteNode(node, paths).props.map(p => p.key);
});
process.stdout.write(JSON.stringify(result));
"""


def case(kind, path=None, *, version="2.21", column=False, stored=False, **values):
    values.setdefault("DataPath", "Source")
    return dict(kind=kind, keys=list(form_fields(version, kind)), path=path,
                values=values, column=column, stored=stored)


def palettes(*cases):
    run = subprocess.run(["node", "-e", SCRIPT], input=json.dumps(cases), cwd=IDE,
                         capture_output=True, encoding="utf-8", check=True)
    return [set(keys) for keys in json.loads(run.stdout)]


# Пропуски допустимы только у свойств, которых нет в файле. Сохранённые проверяем без исключений.
def exceptions(kind):
    if kind == "AutoCommandBar":
        # У встроенной панели на снимках только важность, автозаполнение и выравнивание.
        return set("""Visible UserVisible Enabled ReadOnly EnableContentChange Title TitleTextColor TitleFont ToolTip
                      ToolTipRepresentation Shortcut Width Height HorizontalStretch VerticalStretch
                      GroupHorizontalAlign GroupVerticalAlign AppearanceMode""".split())
    if kind.endswith("Addition"):
        return {"Source", "PlacementArea", "MinWidth"}  # Источник задаёт AdditionSource. Размещение задаёт контейнер.
    if kind.endswith("Field"):
        # В 2.21 вместо флажка Конфигуратор предлагает выбор представления ссылки.
        result = {"MinWidth", "CellHyperlink", "CellHyperlinkDisplayVariant", "AutoEditMode", "AppearanceInCard",
                  "ShowTitleInCard", "WidthInCard", "ShowInCard", "FixInCard"}
        if kind not in ("CheckBoxField", "LabelField", "RadioButtonField"):
            result.add("VerticalAlign")  # На снимках у этих полей есть только положение в группе.
        # Отдельные настройки просмотра и мобильного клиента отсутствуют в настольных палитрах.
        return result | {
            "InputField": {"DropListHint", "ChoiceButtonTitle", "TextSize", "TimeChoiceMode", "ChoiceListButton",
                           "MultipleValuesPicture", "MultipleValueDataPath", "MultipleValuePictureDataPath",
                           "MultipleValuePresentDataPath"},
            "RadioButtonField": {"Orientation", "TumblerRepresentation", "HorizontalStretch", "ItemWidth"},
            "CheckBoxField": {"TumblerRepresentation", "HorizontalStretch"},
            "HTMLDocumentField": {"ReadOnly", "Border"},
            "PictureField": {"ImageScale", "BackgroundShowMode", "PictureColor"},
            "PDFDocumentField": {"Scale", "CurrentPageNumber", "Orientation"},
            "TrackBarField": {"BorderColor"},
            "SpreadSheetDocumentField": {"CellActionsButtonViewMode", "SpreadsheetDocumentMultipleSelectionPanelViewMode"},
        }.get(kind, set())
    # Положение подменю и групп задаёт родитель, клавиши и путь кнопки зависят от команды.
    return {
        "LabelDecoration": {"MinWidth"},
        "PictureDecoration": {"ImageScale", "BackgroundShowMode", "PictureColor", "MinWidth"},
        "Button": {"MinWidth", "Shortcut", "PlacementArea", "DataPath", "ButtonImportance", "OnlyInAllActions", "Parameter",
                   "ShowAsCard", "BackPicture", "BackPictureEffect", "CardPictureAndTitleAlign", "PictureHeight"},
        "CommandBar": {"Shortcut", "AppearanceMode"},
        "ButtonGroup": {"Shortcut", "PlacementArea"},
        "Popup": {"Shortcut", "PlacementArea", "GroupHorizontalAlign", "GroupVerticalAlign", "Importance"},
        "Page": {"GroupHorizontalAlign", "GroupVerticalAlign", "ChildItemsWidth"},
        "UsualGroup": {"ChildItemsWidth", "ShowAsCard"},
        "ColumnGroup": {"Shortcut", "GroupHorizontalAlign", "GroupVerticalAlign", "ShowInCard", "ShowTitleInCard", "FixInCard"},
        # В 2.21 в палитре используются варианты с третьим значением "Авто".
        "Table": {"HorizontalLines", "VerticalLines", "UseAlternationRowColor", "TreeSpecialSearch", "ShowCommandBar",
                  "MinWidth", "FixedLeft", "FixedRight", "AutoMaxCardHeight", "MaxCardHeight", "CardBehaviorOnVerticalCompression",
                  "CellHyperlinksRepresentation"},
    }.get(kind, set())


@unittest.skipUnless(shutil.which("node"), "Для палитры нужен Node.js")
class FormPalette(unittest.TestCase):
    def test_schema_completeness(self):
        # У формы и реквизитов свои редакторы. Панели действий и подсказка вложены в родителя.
        separate = {"Form", "Attribute", "Column", "Command", "Parameter", "ExtendedTooltip",
                    "SelectedItemsActionsPanel", "RowActionsPanel"}
        for version in ("2.20", "2.21"):
            kinds = set(form_elements(version)) - separate
            self.assertEqual(kinds, set(ELEMENT_TYPES) | {"LableField", "LableDecoration"})
            cases = []
            for kind in sorted(kinds):
                for path, values in (
                        (None, dict(CheckBoxType="Tumbler", RadioButtonType="Tumbler", AutoMaxWidth="false",
                                    AutoMaxHeight="false", AutoMaxRowsCount="false", AutoMaxCardHeight="false",
                                    Behavior="Collapsible", ShowAsCard="true", TitleDataPath="Value",
                                    ShowInHeader="true", HeaderDataPath="Value")),
                        (dict(types=["v8:ValueListType"]), dict(ExtendedEditMultipleValues="true")),
                        (dict(types=["xs:decimal"]), dict(column=True)),
                        (dict(composerParent="Report"), dict(DataPath="Report.UserSettings")),
                        (dict(listPart="Filter"), {})):
                    cases.append(case(kind, path, version=version, **values))
                cases.append(case(kind, dict(types=["xs:string"]), version=version, stored=True))
            results = palettes(*cases)
            for i in range(0, len(cases), 6):
                spec = cases[i]
                kind, keys = spec["kind"], set(spec["keys"])
                with self.subTest(version=version, kind=kind):
                    self.assertEqual(keys - results[i+5], set())
                    self.assertEqual(keys - set.union(*results[i:i+5]) - exceptions(kind), set())

    def test_group_behavior(self):
        auto, usual, fold, popup = palettes(*(case("UsualGroup", Behavior=mode)
                                             for mode in ("Auto", "Usual", "Collapsible", "PopUp")))
        self.assertEqual(auto, usual)
        self.assertEqual(popup - usual, {"ControlRepresentation", "HiddenStateTitleBackColor"})
        self.assertEqual(usual - popup, {"ThroughAlign"})
        self.assertEqual(fold - popup, {"Collapsed", "CollapsedRepresentationTitle",
                                       "CollapsedRepresentationItem", "ShowLeftMargin"})
        self.assertLessEqual(popup, fold)
        card, = palettes(case("UsualGroup", ShowAsCard="true"))
        self.assertEqual(card - auto, {"BackPicture", "BackPictureEffect", "CardRepresentationType"})

    def test_group_title_format(self):
        for kind in ("UsualGroup", "Page"):
            plain, bound = palettes(case(kind), case(kind, TitleDataPath="Value"))
            self.assertEqual(bound - plain, {"Format"})
            self.assertNotIn("ChildItemsWidth", bound)

    def test_column_header(self):
        for mode in ("Vertical", "Horizontal", "InCell"):
            hidden, shown, bound = palettes(*(case("ColumnGroup", Group=mode, ShowInHeader=show, HeaderDataPath=path)
                                              for show, path in (("false", "Value"), ("true", ""), ("true", "Value"))))
            self.assertEqual(shown - hidden, {"HeaderPicture", "HeaderHorizontalAlign", "TitleBackColor",
                                              "ShowTitle", "HeaderDataPath"})
            self.assertNotIn("HeaderFormat", hidden)
            self.assertEqual(bound - shown, {"HeaderFormat"})

    def test_description_and_multiple_values(self):
        values = dict(types=["v8:ValueListType"])
        text, types, simple, extended = palettes(
            case("InputField", dict(types=["xs:string"])), case("InputField", dict(types=["v8:TypeDescription"])),
            case("InputField", values), case("InputField", values, ExtendedEditMultipleValues="true"))
        self.assertLessEqual({"AvailableTypes", "TypeDomainEnabled", "InputHint"}, types)
        self.assertFalse({"AvailableTypes", "TypeDomainEnabled", "ChoiceListButton"} & (text | simple))
        self.assertFalse({"Mask", "MinValue", "ChoiceForm", "ExtendedEditMultipleValues"} & types)
        self.assertLessEqual({"MultipleValuesFont", "MultipleValuePictureShape", "ExtendedEditMultipleValues"}, simple)
        self.assertEqual(extended - simple, {"AllowInputEmptyMultipleValues", "AllowMultipleValuesDuplicates",
                                             "ShowCheckBoxesInDropList", "MultipleValuesHyperlink"})

    def test_desktop_rows_and_saved_values(self):
        for kind, hidden in {
            "InputField": {"MinWidth", "AutoEditMode", "ShowInCard", "ChoiceListButton", "CellHyperlinkDisplayVariant"},
            "Button": {"MinWidth", "Parameter", "OnlyInAllActions"},
            "Table": {"MinWidth", "FixedLeft", "FixedRight", "RowFilter", "AutoMaxCardHeight"},
            "LabelDecoration": {"MinWidth"}, "SearchStringAddition": {"MinWidth"},
        }.items():
            plain, saved = palettes(*(case(kind, dict(types=["v8:ValueTable"]), stored=stored) for stored in (False, True)))
            self.assertLessEqual(hidden, saved - plain, kind)

    def test_references_and_unknown_types(self):
        reference = {"ChoiceForm", "ChoiceParameters", "ChoiceParameterLinks", "InputHint"}
        conditional = {"Mask", "Format", "EditFormat", "MinValue", "MaxValue", "MarkNegatives"}
        paths = [dict(dataType="СправочникСсылка.Товары"), dict(types=["cfg:CatalogRef.Goods"]),
                 dict(types=["cfg:Characteristic.Size"]), None, dict(types=["cfg:DefinedType.Code"]),
                 dict(types=[]), dict(dataType="Неизвестно")]
        for index, keys in enumerate(palettes(*(case("InputField", path) for path in paths))):
            with self.subTest(path=paths[index]):
                self.assertLessEqual(reference, keys)
                if index >= 2:
                    self.assertLessEqual(conditional, keys)
        resolved, = palettes(case("InputField", dict(types=["cfg:DefinedType.Code"], baseTypes=["xs:string"])))
        self.assertFalse({"ChoiceForm", "MarkNegatives"} & resolved)

    def test_unknown_table_source(self):
        unknown, ordinary = palettes(case("Table"), case("Table", dict(types=["v8:ValueTable"])))
        self.assertLessEqual({"AutoRefresh", "AutoRefreshPeriod", "Period", "TopLevelParent",
                              "UpdateOnDataChange", "UserSettingsGroup"}, unknown - ordinary)

    def test_dynamic_list_parts(self):
        parts = ("Filter", "ConditionalAppearance", "Group", "Parameters", "Order")
        for keys in palettes(*(case("Table", dict(listPart=key), DataPath="Список." + key) for key in parts)):
            self.assertLessEqual({"ViewMode", "SettingsNamedItemDetailedRepresentation"}, keys)
            self.assertNotIn("AutoRefresh", keys)
