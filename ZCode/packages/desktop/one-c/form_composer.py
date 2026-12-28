"""Tables and scalar columns exposed by a form's settings composer."""

from xml.sax.saxutils import escape

from language import tr


_SETTINGS = (
    ("Use", tr.mark("Использование"), "xs:boolean"),
    ("ReportStructurePicture", tr.mark("КартинкаСтруктурыОтчета"), "v8ui:Picture"),
    ("ReportStructure", tr.mark("СтруктураОтчета"), "xs:string"),
    ("HasSelection", tr.mark("НаличиеВыбора"), "xs:boolean"),
    ("HasFilter", tr.mark("НаличиеОтбора"), "xs:boolean"),
    ("HasOrder", tr.mark("НаличиеПорядка"), "xs:boolean"),
    ("HasConditionalAppearance", tr.mark("НаличиеУсловногоОформления"), "xs:boolean"),
    ("HasOutputParameters", tr.mark("НаличиеПараметровВывода"), "xs:boolean"),
)
_USER_SETTINGS = (
    ("Use", tr.mark("Использование"), "xs:boolean"),
    ("SettingPicture", tr.mark("КартинкаНастройки"), "v8ui:Picture"),
    ("Setting", tr.mark("Настройка"), "xs:string"),
    ("ComparisonType", tr.mark("ВидСравнения"), "dcsset:DataCompositionComparisonType"),
    ("ValuePicture", tr.mark("КартинкаЗначения"), "v8ui:Picture"),
    ("Value", tr.mark("Значение"), ""),
    ("EditInReportForm", tr.mark("РедактированиеВФормеОтчета"), "xs:boolean"),
)
_TABLES = (
    ("Settings", tr.mark("Настройки"), _SETTINGS),
    ("UserSettings", tr.mark("ПользовательскиеНастройки"), _USER_SETTINGS),
    ("FixedSettings", tr.mark("ФиксированныеНастройки"), _SETTINGS),
)
_TYPES = {
    "xs:boolean": tr.mark("Булево"), "xs:string": tr.mark("Строка"), "v8ui:Picture": tr.mark("Картинка"),
    "dcsset:DataCompositionComparisonType": tr.mark("ВидСравненияКомпоновкиДанных"), "": tr.mark("Произвольный"),
}


def paths(prefix):
    result = {}
    for key, name, columns in _TABLES:
        table = prefix + "." + key
        user = key == "UserSettings"
        label = tr("ПользовательскиеНастройкиКомпоновкиДанных") if user else tr("НастройкиКомпоновкиДанных")
        result[table] = dict(kind="Table", table="", member=False, enum=False, title=tr(name), sourceTitle=name,
                             controlName=prefix[:80-len(name)] + name, composerParent=prefix, dataType=label)
        for column, title, datatype in columns:
            suffix = name + title
            result[table + "." + column] = dict(
                kind="CheckBoxField" if datatype == "xs:boolean" else "InputField",
                title=tr(title), sourceTitle=title, types=[datatype] if datatype else [], table=table, member=False, enum=False,
                controlName=prefix[:80-len(suffix)] + suffix, composerParent=table, composerType=tr(_TYPES[datatype]),
                standard=True, alias=table + "." + title)
    return result


def binding(path, version):
    if path.endswith(".UserSettings"):
        complex_mode = "<ComplexSettingsViewMode>Show</ComplexSettingsViewMode>" if version == "2.21" else ""
        return (f"<Autofill>true</Autofill><DataPath>{escape(path)}</DataPath>"
                "<CommandSet><ExcludedCommand>HierarchicalList</ExcludedCommand><ExcludedCommand>List</ExcludedCommand>"
                "<ExcludedCommand>Tree</ExcludedCommand></CommandSet><ShowCommandBar>auto</ShowCommandBar>"
                f"<ViewMode>All</ViewMode>{complex_mode}")
    lines = "HorizontalLinesBWA" if version == "2.21" else "HorizontalLines"
    alternate = "UseAlternationRowColorBWA" if version == "2.21" else "UseAlternationRowColor"
    return ("<Representation>Tree</Representation><Autofill>true</Autofill>"
            f"<{lines}>false</{lines}><{alternate}>true</{alternate}>"
            "<InitialTreeView>ExpandAllLevels</InitialTreeView><InitialRowActivation>Activate</InitialRowActivation>"
            "<EnableStartDrag>true</EnableStartDrag><EnableDrag>true</EnableDrag>"
            f"<DataPath>{escape(path)}</DataPath><ShowCommandBar>auto</ShowCommandBar>")
