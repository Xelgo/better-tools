"""Bindings in managed form XML and its own client module."""
from language import tr
import re
from codecs import BOM_UTF8
from pathlib import Path
from xml.sax.saxutils import escape

from creation import owner_chain, validate_name
from metadata import existing_name, xml
from module_methods import Module, insertion
from module_rules import conflict_message, NO_CONTEXT
from module_slots import FORM_METHODS
from properties import _spans, inspect_xml
from form_events import CALL_TYPES, available, target as event_target, describe_events
from extension_forms import borrowed_items, original


DECL = re.compile(r"(?im)^[ \t]*(?:(?:Асинх|Async)\s+)?(Процедура|Procedure|Функция|Function)\s+(\w+)\s*\(")
PROCEDURE = re.compile(
    r"(?im)^[ \t]*&(НаКлиенте|AtClient|НаСервере|AtServer|НаСервереБезКонтекста|AtServerNoContext"
    r"|НаКлиентеНаСервереБезКонтекста|AtClientAtServerNoContext)"
    r"[ \t]*(?://[^\n]*)?\r?\n(?:[ \t]*(?://[^\n]*)?\r?\n)*"
    r"[ \t]*(?:(Асинх|Async)\s+)?(?:Процедура|Procedure)\s+(\w+)\s*\(([^()]*)\)"
)


def procedures(text):
    for context, asynchronous, name, args in PROCEDURE.findall(text):
        key = context.lower()
        if asynchronous and key not in ("наклиенте", "atclient"):
            continue
        execution = ("НаСервере" if key in ("насервере", "atserver") else
                     "НаСервереБезКонтекста" if key in ("насерверебезконтекста", "atservernocontext") else
                     "НаКлиенте")
        method = dict(name=name, context=execution, count=len(args.split(",")) if args.strip() else 0)
        if asynchronous:
            method["async"] = True
        yield method


def signatures(source):
    methods = list(procedures((source or b"").decode("utf-8-sig")))
    return dict(methods=methods, handlers=[m["name"] for m in methods
                if m["context"] == "НаКлиенте" and m["count"] == 1])


def module(dump, rel):
    relative = (Path(rel).parent / "Form/Module.bsl").as_posix()
    path = dump.path(relative)
    if path != dump.root / relative or (path.exists() and (not path.is_file() or path.stat().st_nlink != 1)):
        raise ValueError(tr("Недопустимый путь модуля формы"))
    return relative, path, path.read_bytes() if path.exists() else None


def buttons(root):
    return (n for section in root if section.tag in ("AutoCommandBar", "ChildItems") for n in section.iter("Button"))


def describe(dump, rel, raw, revision, original_form=None):
    _, _, source = module(dump, rel)
    root = xml(raw)
    events = describe_events(root, original_form)
    inherited = borrowed_items(root)
    prefix = ""
    if inherited:
        prefix = xml(dump.path("Configuration.xml")).findtext("Configuration/Properties/NamePrefix", "")
        # A missing callType on a borrowed event round-trips through Designer as Before.
        for event in events["events"]:
            for binding in event["bindings"]:
                binding["callType"] = binding["callType"] or "before"
    for ref, target in events["eventTargets"].items():
        target["borrowed"] = bool(inherited and event_target(root, ref) in inherited)
        if target["borrowed"]:
            for rows in target["bindings"].values():
                for binding in rows:
                    binding["callType"] = binding["callType"] or "before"
    return dict(
        moduleRevision=revision(source) if source is not None else "missing",
        borrowed=bool(inherited), extensionPrefix=prefix, **signatures(source), **events,
        commands=[dict(name=c.get("name"), handler=c.findtext("Action", ""))
                  for c in root.findall("Commands/Command")],
        buttons=[dict(name=b.get("name"), command=b.findtext("CommandName", ""))
                 for b in buttons(root) if b.get("name")],
    )


GENERATIONS = {"client": "НаКлиенте", "server": "НаСервере", "serverNoContext": "НаСервереБезКонтекста"}


def handler_source(source, name, create, context, args, generation=None, *, empty_body=False, alternatives=()):
    if name.casefold() in NO_CONTEXT.get(context.casefold(), FORM_METHODS):
        raise ValueError(conflict_message(name))
    if generation is not None and (not isinstance(generation, str) or generation not in GENERATIONS
                                   or context != "НаКлиенте" and GENERATIONS[generation] != context):
        raise ValueError(tr("Недоступный вариант создания обработчика для этого события"))
    helper_context = GENERATIONS.get(generation) if context == "НаКлиенте" and generation != "client" else None
    text = (source or b"").decode("utf-8-sig")
    names = [s for _, s in DECL.findall(text)]
    declared = [s for s in names if s.casefold() == name.casefold()]
    if helper_context and (declared or create is not True):
        raise ValueError(tr("Для создания пары укажите имя новой клиентской процедуры"))
    if declared:
        counts = {len(variant.split(",")) if variant else 0 for variant in (args, *alternatives)}
        if len(declared) != 1 or not any(m["name"] == declared[0] and m["context"] == context and
                                        m["count"] in counts for m in procedures(text)):
            options = tr(" или ").join(f"({variant})" for variant in (args, *alternatives))
            raise ValueError(tr("Нужна процедура &{context} с параметрами {options}",
                                {"context": context, "options": options}))
        return source
    if create is not True:
        raise ValueError(tr("Обработчик не найден. Выберите процедуру или разрешите её создание."))
    nl = "\n" if "\n" in text and "\r\n" not in text else "\r\n"
    call = helper = ""
    if helper_context:
        helper = validate_name(name + helper_context)
        if any(s.casefold() == helper.casefold() for s in names):
            raise ValueError(tr("Имя серверной процедуры уже занято · {helper}", {'helper': helper}))
        if not empty_body:
            call = helper + "();"
    block = nl.join(["&" + context, f"Процедура {name}({args})", "\t" + call, "КонецПроцедуры", ""])
    if helper:
        block += nl.join(["", "&" + helper_context, f"Процедура {helper}()", "\t", "КонецПроцедуры", ""])
    try:
        parsed = Module(text)
    except ValueError:
        parsed = None
    # If the body is known, never append a handler after initialization.
    pos = insertion(parsed, None, None) if parsed and parsed.body else len(text)
    if pos:
        block = nl * 2 + block
    if text.startswith(nl * 2, pos):
        block = block.removesuffix(nl)
    elif text and not pos:
        block += nl
    bom = BOM_UTF8 if not source or source.startswith(BOM_UTF8) else b""
    return bom + (text[:pos] + block + text[pos:]).encode()


def event_slot(root, item, event, handler, call_type):
    """Match the selected hook, keeping other hooks of the same event intact."""
    inherited = item in borrowed_items(root)
    if len(item.findall("Events")) > 1:
        raise ValueError(tr("Обнаружено несколько секций событий"))
    current = {}
    for node in item.findall(f"Events/Event[@name='{event}']"):
        mode = node.get("callType", "")
        if len(node) or node.attrib.keys() - {"name", "callType"} or mode and mode not in CALL_TYPES:
            raise ValueError(tr("Составной обработчик нельзя заменить"))
        if inherited:
            mode = mode or "Before"
        if mode in current:
            raise ValueError(tr("Для события уже есть несколько привязок одного типа"))
        current[mode] = node
    if inherited:
        if not handler and call_type is None and len(current) > 1:
            raise ValueError(tr("Уточните режим вызова обработчика, чтобы снять привязку"))
        if not handler and call_type is None and len(current) == 1:
            mode = next(iter(current))
        else:
            mode = next((k for k, v in CALL_TYPES.items() if v == (call_type or "after")), None)
        if not mode:
            raise ValueError(tr("Недоступный режим вызова обработчика"))
        if handler and {"Before", "Override"} <= current.keys() | {mode}:
            raise ValueError(tr("Для одного события нельзя одновременно выбрать «Перед» и «Вместо»"))
    else:
        if call_type or len(current) > 1:
            raise ValueError(tr("Режим перехвата доступен только для заимствованных событий"))
        mode = next(iter(current), "")
    existing = current.get(mode)
    if not handler and existing is None:
        raise ValueError(tr("Обработчик не назначен"))
    attribute = f' callType="{mode}"' if mode else ""
    return existing, f'<Event name="{event}"{attribute}>{handler}</Event>', mode


def bind(raw, button, command, handler, title, event=None, before_button=None, event_ref="0",
         call_type=None, original_form=None):
    root = xml(raw)
    if root.tag != "Form":
        raise ValueError(tr("Нужна управляемая форма"))
    refs = {root: "0"}
    for parent in root.iter():
        for i, item in enumerate(parent):
            refs[item] = refs[parent] + "." + str(i)
    edits = []

    def insert(parent, content, before=()):
        child = next((c for c in parent if c.tag in before), None)
        target = child if child is not None else parent
        ref = refs[target]
        start, end = _spans(raw, {ref}, whole=True)[ref]
        value = b"\r\n\t" + content.encode()
        if child is not None:
            edits.append((start, start, value))
        elif raw[end-2:end] == b"/>":
            edits.append((end-2, end, b">" + value + b"</" + parent.tag.encode() + b">"))
        else:
            offset = raw.rindex(b"</" + parent.tag.encode(), start, end)
            edits.append((offset, offset, value))

    def assign(parent, tag, value, before):
        nodes = parent.findall(tag)
        if not nodes:
            insert(parent, f"<{tag}>{value}</{tag}>", before)
            return
        if len(nodes) != 1 or nodes[0].attrib or len(nodes[0]):
            raise ValueError(tr("Составная привязка доступна только для просмотра"))
        if nodes[0].text != value:
            ref = refs[nodes[0]]
            start, end, prefix, suffix = _spans(raw, {ref})[ref]
            edits.append((start, end, prefix + value.encode() + suffix))

    def named(nodes, name):
        matches = [x for x in nodes if x.get("name", "").casefold() == name.casefold()]
        if len(matches) > 1 or matches and matches[0].get("name") != name:
            raise ValueError(tr("Уточните имя с учётом регистра — {name}", {'name': name}))
        return matches[0] if matches else None

    def apply():
        result = raw
        for start, end, content in sorted(edits, key=lambda e: e[0], reverse=True):
            result = result[:start] + content + result[end:]
        xml(result)
        return result

    if event:
        item = event_target(root, event_ref)
        parent = item.find("Events")
        current, fragment, mode = event_slot(root, item, event, handler, call_type)
        if current is not None:
            if handler and current.text == handler:
                return raw
            ref = refs[parent if not handler and len(parent)==1 else current]
            start, end = _spans(raw, {ref}, whole=True)[ref]
            edits.append((start, end, fragment.encode() if handler else b""))
        elif parent is None:
            insert(item, "<Events>" + fragment + "</Events>", ("ChildItems","Attributes","Commands","Parameters","CommandInterface","BaseForm"))
        else:
            order = [e["event"] for e in available(root, item, original_form)]
            later = set(order[order.index(event)+1:])
            anchor = next((c for c in parent if c.get("name") in later or (
                c.get("name") == event and mode != "After" and c.get("callType") == "After")), None)
            if anchor is None:
                insert(parent, fragment)
            else:
                ref = refs[anchor]
                at = _spans(raw, {ref}, whole=True)[ref][0]
                edits.append((at, at, fragment.encode()))
        return apply()

    index = max((int(n.get("id")) for n in root.iter() if n.get("id", "").isdigit()), default=0) + 1
    cmd = named(root.findall("Commands/Command"), command)
    if cmd is None:
        fragment = (f'<Command name="{command}" id="{index}"><Title><v8:item><v8:lang>ru</v8:lang>'
                    f'<v8:content>{escape(title or command)}</v8:content></v8:item></Title>'
                    f'<Action>{handler}</Action></Command>')
        commands = root.find("Commands")
        if commands is None:
            insert(root, "<Commands>" + fragment + "</Commands>", ("CommandInterface", "Parameters", "BaseForm"))
        else:
            insert(commands, fragment)
    else:
        assign(cmd, "Action", handler, ("FunctionalOptions", "Representation", "ModifiesSavedData",
                                        "CurrentRowUse", "AssociatedTableElementId"))
    if not button:
        return apply()
    target = "Form.Command." + command
    btn = named(buttons(root), button)
    if btn is None:
        used = {n.get("name", "").casefold() for g in root if g.tag in ("ChildItems","AutoCommandBar") for n in g.iter()}
        if {button.casefold(), (button+"РасширеннаяПодсказка").casefold()} & used:
            raise ValueError(tr("Имя элемента уже занято"))
        fragment = (f'<Button name="{button}" id="{index+1}"><Type>UsualButton</Type>'
                    f'<CommandName>{target}</CommandName>'
                    f'<ExtendedTooltip name="{button}РасширеннаяПодсказка" id="{index+2}"/></Button>')
        items = root.find("ChildItems")
        if items is None:
            insert(root, "<ChildItems>" + fragment + "</ChildItems>",
                   ("Attributes", "Commands", "Parameters", "CommandInterface","BaseForm"))
        else:
            if before_button:
                anchor = named(items, before_button)
                if anchor is None:
                    raise ValueError(tr("Позиция кнопки изменилась"))
                ref = refs[anchor]
                start = _spans(raw, {ref}, whole=True)[ref][0]
                edits.append((start, start, fragment.encode()))
            else:
                insert(items, fragment)
    else:
        assign(btn, "CommandName", target, ("Parameter", "ExtendedTooltip", "Events"))
    return apply()


def edit(raw, spec, support, mode, original):
    """Edit only a local command. The module and the buttons remain in place."""
    if not isinstance(spec, dict) or not (spec.keys() == {"name", "handler"} or
                                         spec.keys() == {"name", "remove"} and spec["remove"] is True):
        raise ValueError(tr("Укажите команду формы"))
    name = existing_name(spec["name"])
    root = xml(raw)
    matches = [c for c in root.findall("Commands/Command") if c.get("name", "").casefold() == name.casefold()]
    if len(matches) != 1 or matches[0].get("name") != name:
        raise ValueError(tr("Команда формы «{name}» не найдена или неоднозначна.", {"name": name}))
    command = matches[0]
    inherited = borrowed_items(root)
    if command in inherited or original is not None and any(
            c.get("name", "").casefold() == name.casefold() for c in original.findall("Commands/Command")):
        raise ValueError(tr('Команда "{command}" принадлежит основной форме. Укажите другое имя.', {"command": name}))
    refs = {root: "0"}
    for parent in root.iter():
        for index, item in enumerate(parent):
            refs[item] = f"{refs[parent]}.{index}"
    touched = {command}
    edits = {}
    if spec.get("remove"):
        edits[refs[command]] = b""
        target = "form.command." + name.casefold()
        for button in buttons(root):
            for link in button.findall("CommandName"):
                if (link.text or "").strip().casefold() != target:
                    continue
                if button in inherited or link.attrib or len(link):
                    raise ValueError(tr("Составная привязка доступна только для просмотра"))
                touched.add(button)
                edits[refs[link]] = b"<CommandName>0</CommandName>"
    else:
        actions = command.findall("Action")
        if len(actions) > 1 or any(a.attrib or len(a) for a in actions):
            raise ValueError(tr("Составная привязка доступна только для просмотра"))
        if spec["handler"] == "" and actions:
            edits[refs[actions[0]]] = b""
    if not mode:
        raise ValueError(tr("Форма доступна только для чтения"))
    if support.rules:
        nodes = inspect_xml(raw)["nodes"]
        support.annotate(nodes, mode)
        writable = {n["id"] for n in nodes if n["support"]}
        if any(refs[item] not in writable for item in touched):
            raise ValueError(tr("Изменение элемента запрещено правилами поддержки"))
    if "handler" in spec and spec["handler"] != "":
        return bind(raw, None, name, existing_name(spec["handler"]), ""), name
    spans = _spans(raw, edits, whole=True)
    for ref, (start, end) in sorted(spans.items(), key=lambda pair: pair[1], reverse=True):
        raw = raw[:start] + edits[ref] + raw[end:]
    return raw, None if spec.get("remove") else name


def save(dump, rel, raw, binding, data, revision, document, commit, conflict):
    parts = Path(rel).parts
    if (len(parts) < 4 or parts[-2:] != ("Ext", "Form.xml")
            or parts[-4] not in ("Forms", "CommonForms") or not isinstance(binding, dict)):
        raise ValueError(tr("Нужна управляемая форма"))
    owner_chain(dump, "/".join(parts[:-2]) + ".xml")
    event = binding.get("event")
    event_ref = binding.get("elementRef","0")
    call_type = binding.get("callType")
    if call_type is not None and call_type not in CALL_TYPES.values():
        raise ValueError(tr("Недоступный режим вызова обработчика"))
    handler = "" if event and binding.get("handler") == "" else validate_name(binding.get("handler"))
    button = command = None
    context, args = "НаКлиенте", "Команда"
    alternatives = ()
    source = None
    if event:
        root = xml(raw)
        item = event_target(root,event_ref)
        source = original(dump, rel) if root.find("BaseForm") is not None else None
        signature = next((e for e in available(root, item, source) if e["event"] == event), None)
        if not signature:
            raise ValueError(tr("Событие недоступно для этой формы"))
        context, args = signature["context"], signature["args"]
        alternatives = signature.get("alternatives", ())
    else:
        if call_type:
            raise ValueError(tr("Режим перехвата недоступен для действия команды"))
        command = validate_name(binding.get("command"))
        if b"<BaseForm" in raw:
            source = original(dump, rel)
            if source and any(c.get("name", "").casefold() == command.casefold()
                              for c in xml(source[1]).findall("Commands/Command")):
                raise ValueError(tr("Команда \"{command}\" принадлежит основной форме. Укажите другое имя.", {'command': format(command)}))
        if "button" in binding:
            button = validate_name(binding["button"])
            # 放置原命令的按钮不改变动作，已有过程可以没有参数。
            if xml(raw).findtext(f"Commands/Command[@name='{command}']/Action") == handler:
                alternatives = ("",)
    title = binding.get("title", "")
    if not isinstance(title, str) or len(title) > 255:
        raise ValueError(tr("Недопустимый заголовок команды"))
    address, path, old = module(dump, rel)
    if binding.get("moduleRevision") != (revision(old) if old is not None else "missing"):
        raise ValueError(tr("Модуль формы изменился. Повторите привязку."))
    updated = handler_source(old, handler, binding.get("createHandler"), context, args,
                             binding.get("generation"), empty_body=call_type == "instead",
                             alternatives=alternatives) if handler else old
    if not dump.permission(address, old, data)[0]:
        raise ValueError(tr("Модуль формы заблокирован правилами поддержки"))
    projected = bind(raw, button, command, handler, title, event, binding.get("before"), event_ref,
                     call_type, source)
    result = document(dump, rel, projected)
    commit_pair(dump, rel, raw, projected, (address, path, old, updated), data, commit, conflict)
    result["bindingInfo"]["moduleRevision"] = revision(updated) if updated is not None else "missing"
    result["bindingInfo"].update(signatures(updated))
    return result


def commit_pair(dump, rel, raw, projected, changes, data, commit, conflict):
    address, path, old, updated = changes
    commit(dump, address, path, old, updated, data, conflict)
    try:
        if (path.read_bytes() if path.exists() else None) != updated:
            raise ValueError(tr("Модуль формы изменился"))
        commit(dump, rel, dump.path(rel), raw, projected, data, conflict)
    except Exception:
        if old != updated and path.read_bytes() == updated:
            if old is None:
                path.unlink()
            else:
                commit(dump, address, path, updated, old, data, conflict)
        raise
