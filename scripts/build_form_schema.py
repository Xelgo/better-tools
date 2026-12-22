"""Regenerate the offline Designer form catalog from a directory of platform plugins.

Run from the workspace root. Review the JSON diff and run tests/check_form_platform.py
when changing either profile.
"""

import json
import sys
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

plugins = (
    Path(sys.argv[1])
    if len(sys.argv) > 1
    else next(Path("C:/Program Files/1C/1CE/components").glob("*-2026.2.2*/plugins"))
)


def jar(pat):
    return zipfile.ZipFile(next(plugins.glob("*dt." + pat + "_*.jar")))


def schema(v):
    z = jar("platform_v" + v)
    enums = {}
    for n in z.namelist():
        if n.endswith(".xdto"):
            for package in ET.fromstring(z.read(n)):
                for item in package:
                    if item.tag.endswith("}valueType") and len(item):
                        values = [c.text for c in item if c.tag.endswith("}enumeration")]
                        if values and (
                            "/layouter" not in package.get("targetNamespace")
                            and "/hippo" not in package.get("targetNamespace")
                        ):
                            enums[item.get("name")] = values
    packages = ET.fromstring(z.read("resources/v" + v + "/xdto/mngbase.xdto"))
    sc = {
        e.get("name"): e
        for pkg in packages
        if pkg.get("targetNamespace") == "http://v8.1c.ru/8.3/xcf/logform"
        for e in pkg
    }
    z.close()
    elements = {c.get("name"): c.get("type").split(":")[-1] for c in sc["ChildItems"]}
    elements.update(
        Form="Form",
        Attribute="FormAttribute",
        Command="FormCommand",
        Parameter="FormParameter",
        Column="FormAttributeColumn",
        ExtendedTooltip="LabelDecoration",
    )

    def properties(k):
        if k in ("FormVisualEntity", "FormItemBase"):
            return {}
        e = sc[k]
        props = {}
        for c in e:
            key = c.get("localName", c.get("name"))
            if c.get("form") == "Attribute" or key in (
                "ChildItems",
                "Events",
                "BaseForm",
                "Attributes",
                "Commands",
                "Parameters",
                "Columns",
            ):
                continue
            props[key] = (c.get("type", "").split(":")[-1], c.get("default"))
        return props

    types = {}
    for k in dict.fromkeys([*elements.values(), "Field", "Decoration", "Addition", "GroupBase"]):
        base = sc[k].get("base", "").split(":")[-1]
        types[k] = (
            base if base in ("Field", "GroupBase", "Addition", "Decoration") else "",
            properties(k),
        )
    enums["SpreadSheetDocumentScrollBarUse"] = ["AutoUse", "true", "false"]
    return types, enums, elements


u = jar("form.ui")
labels = {}
for line in u.read("localization/FeatureNames_ru.properties").decode("unicode_escape").splitlines():
    if "=" in line and "|" in line:
        k, v = line.split("=", 1)
        kind, key = k.strip().split("|", 1)
        labels.setdefault(key.lower(), v.strip())
        labels[kind + "|" + key] = v.strip()

u.close()
extra = """AdditionSource Источник дополнения
AutoEditMode Автоматическое редактирование
AutoShowState Автопоказ состояния
CommandSet Состав команд
CurrentPageNumber Номер текущей страницы
CustomSettingsFolder Группа пользовательских настроек
Customizable Изменять форму
DetailsData Данные расшифровки
EqualColumnsWidth Одинаковая ширина колонок
EqualItemsWidth Одинаковая ширина элементов
FillCheck Проверка заполнения
FillStdCommands Заполнять стандартными командами
FixedLeft Фиксация слева
FixedRight Фиксация справа
HAlign Горизонтальное положение
Hiperlink Гиперссылка
ImageScale Масштаб картинки
MainAttribute Основной реквизит
ModifiesSavedData Изменяет сохраняемые данные
RadioButtonType Вид переключателя
ReportFormType Вид формы отчёта
Save Сохранение
TreeSpecialSearch Специальный поиск в дереве
VariantAppearance Оформление варианта
All Все
Ask Спрашивать
CurrentOrFirst Текущее или первое
CurrentOrLast Текущее или последнее
DontChangeBehavior Не менять поведение
DontCheck Не проверять
First Первое
GroupBox Рамка
Last Последнее
Line Линия
MakeDisable Отключить
Margin Отступ
PictureAndText Картинка и текст
QuickAccess Быстрый доступ
RealTime Оперативное
Rect Прямоугольник
ShowError Выдавать ошибку
ShowOnComposition Показывать при компоновке
TitlesLeftDataAuto Заголовки слева, данные автоматически
TitlesLeftDataLeft Заголовки и данные слева
TitlesLeftDataRight Заголовки слева, данные справа
TitlesRightDataLeft Заголовки справа, данные слева
TitlesRightDataRight Заголовки и данные справа
UseContentHeight По содержимому
UseHeightInFormRows В строках формы
UseHeightInTableRows В строках таблицы
false Нет
true Да
auto Авто"""
for line in extra.splitlines():
    key, text = line.split(" ", 1)
    labels[key.lower()] = text


def catalog(version):
    ts, es, els = schema(version)
    # Defaults actually suppressed by Designer (ibcmd import/export).
    overrides = {
        "Field": {"EditMode": "Enter"},
        "InputField": {
            "AutoChoiceIncomplete": "auto",
            "QuickChoice": "auto",
            "ChoiceFoldersAndItems": "Auto",
        },
        "UsualGroup": {"CurrentRowUse": "Auto", "Group": "HorizontalIfPossible"},
        "Pages": {"CurrentRowUse": "Auto", "PagesRepresentation": "Auto"},
        "Button": {"HorizontalStretch": "false", "VerticalStretch": "false"},
        "Table": {"AutoMaxRowsCount": "true", "MaxRowsCount": "0", "AllowGettingCurrentRowURL": None},
        "SpreadSheetDocumentField": {
            "ShowCellNames": "false",
            "ShowRowAndColumnNames": "false",
            "VerticalScrollBar": "AutoUse",
            "HorizontalScrollBar": "AutoUse",
            "DrawingSelectionShowMode": "Auto",
        },
        "RadioButtonField": {"RadioButtonType": "Auto"},
        "CheckBoxField": {"CheckBoxType": "Auto"},
    }
    if version == "8.5.1":
        for kind in ("Form", "UsualGroup", "Page"):
            overrides.setdefault(kind, {})["Group"] = "Auto"
    for kind, values in overrides.items():
        p = ts[kind][1]
        for k, v in values.items():
            p[k] = (p[k][0], v)

    # Designer places command references after button dimensions.
    def move(kind, keys, before):
        p = ts[kind][1]
        moved = {k: p.pop(k) for k in keys.split()}
        seq = list(p.items())
        i = list(p).index(before)
        p.clear()
        p.update(seq[:i] + list(moved.items()) + seq[i:])

    move("Button", "CommandName Parameter DataPath", "Picture")
    move("FormAttribute", "Title", "Type")
    move("FormAttributeColumn", "Title", "Type")
    enums = {}
    names = {}
    for kind, (base, props) in ts.items():
        for key, (t, v) in props.items():
            names[key] = labels.get(key.lower(), key)
            if t in es:
                assert v is None or v in es[t], (kind, t, v)
                enums[t] = {s: labels.get(t + "|" + s, labels.get(s.lower(), s)) for s in es[t]}
    return {"elements": els, "types": ts, "enums": enums, "labels": names}


base = catalog("8.3.27")
new = catalog("8.5.1")
delta = {
    section: {k: v for k, v in data.items() if base[section].get(k) != v}
    for section, data in new.items()
}
for section in ("elements", "types"):
    assert not base[section].keys() - new[section].keys()
print(
    {section: len(data) for section, data in base.items()},
    {section: len(data) for section, data in delta.items()},
)
out = Path("ZCode/packages/desktop/one-c/form_schema.json")


def dump(v):
    return json.dumps(v, ensure_ascii=False, separators=(",", ":"))


def section(data):
    if data is base["types"] or data is delta["types"]:

        def render(pair):
            parent, props = pair
            return (
                "["
                + dump(parent)
                + ", {\n"
                + ",\n".join("    " + dump(k) + ": " + dump(v) for k, v in props.items())
                + "\n  }]"
            )

        return "{\n" + ",\n".join("  " + dump(k) + ": " + render(v) for k, v in data.items()) + "\n}"
    return "{\n" + ",\n".join("  " + dump(k) + ": " + dump(v) for k, v in data.items()) + "\n}"


def profile(p):
    return "{\n" + ",\n".join(dump(k) + ": " + section(v) for k, v in p.items()) + "\n}"


out.write_text('{\n"2.20": ' + profile(base) + ',\n"2.21": ' + profile(delta) + "\n}\n", encoding="utf8")
