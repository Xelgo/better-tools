"""Typed ChildItems and the auxiliary XML emitted by the managed form designer."""
from language import tr
from xml.sax.saxutils import escape

import choice_forms
from creation import validate_name


LAYOUT = ("UsualGroup", "InvisibleGroup", "Pages", "CommandBar", "InputField", "Button", "Table",
          "LabelDecoration", "PictureDecoration", "FormItemAddition")
PANELS = {"AutoCommandBar", "CommandBar", "ContextMenu", "ButtonGroup", "Popup", "SearchControlAddition"}
KINDS = {
    **dict.fromkeys(("Form", "UsualGroup", "Page"), LAYOUT),
    **dict.fromkeys(sorted(PANELS), ("ButtonGroup", "Popup", "Button", "FormItemAddition")),
    **dict.fromkeys(("Table", "ColumnGroup"), ("ColumnGroup", "InputField")),
    "Pages": ("Page",),
}
NAMES = {
    "UsualGroup": "Группа", "InvisibleGroup": "Группа", "Pages": "Группа", "CommandBar": "Группа",
    "Page": "Страница", "InputField": "Поле", "Button": "Кнопка", "Table": "Таблица",
    "LabelDecoration": "Декорация", "PictureDecoration": "Декорация", "FormItemAddition": "ДополнениеЭлементаФормы",
    "ColumnGroup": "Группа", "Popup": "Подменю", "ButtonGroup": "ГруппаКнопок",
}
ADDITIONS = {
    "SearchStringRepresentation": ("SearchStringAddition", "СтрокаПоиска"),
    "ViewStatusRepresentation": ("ViewStatusAddition", "СостояниеПросмотра"),
    "SearchControl": ("SearchControlAddition", "УправлениеПоиском"),
}
MENU = ("ContextMenu", "КонтекстноеМеню")
TIP = ("ExtendedTooltip", "РасширеннаяПодсказка")
TABLE = (MENU, ("AutoCommandBar", "КоманднаяПанель"), TIP)


def main_list_binding(path):
    # The form supplies the commands and search for its main list.
    return ("<Representation>List</Representation><CommandBarLocation>None</CommandBarLocation>"
            f"<DefaultItem>true</DefaultItem><DataPath>{escape(path)}</DataPath><ShowCommandBar>false</ShowCommandBar>")


def table_command_bar(attrs, main_list):
    if main_list:
        return f"<AutoCommandBar {attrs}><Autofill>false</Autofill></AutoCommandBar>"
    return f"<AutoCommandBar {attrs}/>"


def controls(root):
    return [node for section in root if section.tag in ("AutoCommandBar", "ChildItems")
            for node in section.iter() if node.get("name")]


def find(items, name):
    found = [c for c in items if c.get("name") == name]
    if len(found) != 1:
        raise ValueError(tr("Элемент формы отсутствует или его имя неоднозначно · {name}", {'name': name}))
    return found[0]


def companions(kind):
    if kind == "Table":
        return TABLE
    if kind in ("InputField", "LabelField", "CheckBoxField", "LabelDecoration", "PictureDecoration",
                "FormItemAddition"):
        return (MENU, TIP)
    return (TIP,)


def reserved_names(kind, candidate):
    yield candidate
    for _, suffix in companions(kind):
        yield candidate + suffix
    if kind == "Table":
        for _, suffix in ADDITIONS.values():
            yield from reserved_names("FormItemAddition", candidate + suffix)


def check_placement(working, parent, available, path, kind, *, borrowed):
    info = available.get(path) if path else None
    if path and not info:
        message = tr("Путь к данным не найден. Проверьте имя и сохраните новые реквизиты объекта.")
        if borrowed:
            message += " " + tr("Чтобы добавить используемые поля, повторите borrow_metadata с mainAttribute=Form.")
        raise ValueError(message)
    if info:
        allowed = {"Table"} if info["kind"] == "Table" else {"InputField", "LabelField"}
        if info["kind"] == "CheckBoxField":
            allowed.add("CheckBoxField")
        if kind not in allowed:
            raise ValueError(tr("Вид элемента не подходит к типу данных"))
        if info["table"]:
            if parent.tag not in ("Table", "ColumnGroup"):
                raise ValueError(tr("Разместите колонку в таблице с путём {value}", {'value': info["table"]}))
            table = next((c for c in working if c.tag == "Table" and parent in c.iter()), None)
            if table is None or table.findtext("DataPath") != info["table"]:
                raise ValueError(tr("Колонка не принадлежит этой таблице"))
        elif parent.tag in ("Table", "ColumnGroup"):
            raise ValueError(tr("В таблицу можно добавить только её колонки"))
    placement = "InputField" if info and kind in ("CheckBoxField", "LabelField") else kind
    if placement not in KINDS.get(parent.tag, ()):
        raise ValueError(tr("Элемент этого вида нельзя разместить в выбранном контейнере"))


def template(root, spec, available, source_names=()):
    if not isinstance(spec, dict) or not all(isinstance(v, str) for k, v in spec.items() if k != "dataPaths"):
        raise ValueError(tr("Проверьте параметры элемента формы"))
    working = controls(root)
    parent = find(working, spec["parent"]) if spec.get("parent") else root
    paths = spec.get("dataPaths")
    if "dataPaths" in spec:
        if (not isinstance(paths, list) or not paths or not all(isinstance(p, str) and p for p in paths)
                or spec.keys() - {"dataPaths", "parent", "before"}):
            raise ValueError(tr("Проверьте пути к данным"))
    path = spec.get("dataPath", "").strip()
    kind = spec.get("kind") or available.get(path, {}).get("kind")
    base = root.find("BaseForm")
    if not paths:
        check_placement(working, parent, available, path, kind, borrowed=base is not None)
    source = spec.get("source", "")
    addition = spec.get("additionType") or "SearchStringRepresentation"
    if kind == "FormItemAddition":
        if addition not in ADDITIONS or source and find(working, source).tag != "Table":
            raise ValueError(tr("Выберите тип дополнения и таблицу формы"))
    elif source or spec.get("additionType"):
        raise ValueError(tr("Источник дополнения доступен только для дополнения формы"))
    command = spec.get("command", "")
    if command:
        validate_name(command)
        if kind != "Button":
            raise ValueError(tr("Команда доступна только для кнопки"))
        command = next((c.get("name") for c in root.findall("Commands/Command")
                        if c.get("name", "").casefold() == command.casefold()), command)

    # Deleted inherited elements may still occupy names and IDs in the base snapshot.
    all_items = working + (controls(base) if base is not None else [])
    taken = {n.get("name").casefold() for n in all_items}
    taken.update(source_names)
    highest = max((int(e.get("id")) for e in all_items if e.get("id", "").isdigit()), default=0)

    def tag_name(key):
        nonlocal highest
        highest += 1
        return f'name="{key}" id="{highest}"'

    def unique(kind, name, field, key):
        stem = validate_name(name or field.get("controlName") or key.split(".")[-1] or NAMES[kind])
        number = 0 if name or key else 1
        while True:
            suffix = str(number) if number else ""
            candidate = stem[:80-len(suffix)] + suffix
            names = {value.casefold() for value in reserved_names(kind, candidate)}
            if taken.isdisjoint(names):
                taken.update(names)
                return candidate
            if name:
                raise ValueError(tr("Имя элемента уже занято — {name}", {'name': name}))
            number += 1

    def auxiliary(kind, name, main_list=False):
        return "".join(table_command_bar(tag_name(name + suffix), main_list) if tag == "AutoCommandBar"
                       else f'<{tag} {tag_name(name + suffix)}/>' for tag, suffix in companions(kind))

    def addition_source(table, mode):
        return f"<AdditionSource><Item>{escape(table)}</Item><Type>{mode}</Type></AdditionSource>"

    def build(kind, key="", name="", title=""):
        field = available[key] if key else {}
        candidate = unique(kind, name, field, key)
        tag = {"InvisibleGroup": "UsualGroup", "FormItemAddition": ADDITIONS[addition][0]}.get(kind, kind)
        parts = [f"<{tag} {tag_name(candidate)}>"]
        main_list = field.get("mainList", False)
        if field.get("choice"):
            parts.append(choice_forms.binding(key, field["choice"]))
        elif main_list:
            parts.append(main_list_binding(key))
        elif key:
            parts.append(f"<DataPath>{escape(key)}</DataPath>")
        if field.get("defaultItem"):
            parts.append("<DefaultItem>true</DefaultItem>")
        if kind == "Button":
            style = "CommandBarButton" if parent.tag in PANELS else "UsualButton"
            parts.append(f"<Type>{style}</Type><CommandName>{'Form.Command.' + command if command else '0'}</CommandName>")
        if kind == "FormItemAddition" and source:
            parts.append(addition_source(source, addition))
        value = title or field.get("title") or (name if kind == "UsualGroup" else "")
        if kind == "LabelDecoration" and not value:
            value = candidate
        if len(value) > 4096:
            raise ValueError(tr("Слишком длинный заголовок"))
        if value:
            formatted = ' formatted="false"' if kind in ("LabelDecoration", "PictureDecoration") else ""
            parts.append(f'<Title{formatted} xmlns:v8="http://v8.1c.ru/8.1/data/core"><v8:item><v8:lang>ru</v8:lang>'
                         f'<v8:content>{escape(value)}</v8:content></v8:item></Title>')
        if kind in ("UsualGroup", "InvisibleGroup"):
            parts.append("<Group>Vertical</Group>")
        if kind == "InvisibleGroup":
            parts.append("<Representation>None</Representation><ShowTitle>false</ShowTitle>")
        if field.get("enum") and kind == "InputField":
            parts.append("<DropListButton>true</DropListButton><QuickChoice>true</QuickChoice>")
        parts.append(auxiliary(kind, candidate, main_list))
        if kind == "Table":
            for mode, (child, suffix) in ADDITIONS.items():
                control = candidate + suffix
                parts.extend([f"<{child} {tag_name(control)}>", addition_source(candidate, mode),
                              auxiliary("FormItemAddition", control), f"</{child}>"])
            if key:
                columns = [build(meta["kind"], col)[0] for col, meta in available.items()
                           if meta["table"] == key and not meta.get("standard")]
                if columns:
                    parts.extend(["<ChildItems>", *columns, "</ChildItems>"])
        parts.append(f"</{tag}>")
        return "".join(parts), candidate

    if paths:
        # One set of names and IDs for the entire insertion, including generated columns.
        fragments, names, skipped = [], [], []
        tables = set()
        for key in dict.fromkeys(paths):
            field = available.get(key, {})
            if field.get("table") in tables:
                continue
            try:
                check_placement(working, parent, available, key, field.get("kind"), borrowed=base is not None)
                fragment, name = build(field["kind"], key)
            except ValueError as error:
                skipped.append(f"{key} — {error}")
                continue
            fragments.append(fragment)
            names.append(name)
            if field["kind"] == "Table":
                tables.add(key)
        if not names:
            raise ValueError(tr("Не удалось добавить поля. {join}", {'join': (" · ".join(skipped))}))
        return parent, "".join(fragments), dict(names=names, skipped=skipped)

    content, name = build(kind, path, spec.get("name", ""), spec.get("title", ""))
    return parent, content, name
