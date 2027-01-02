"""Local editor for 1C Designer XML exports. Python 3.11+."""
import argparse
import codecs
from contextlib import ExitStack, nullcontext
import hashlib
from http.server import ThreadingHTTPServer
from socketserver import TCPServer
import json
import os
from pathlib import Path
import re
import select
import shutil
import signal
import socket
import sys
import tempfile
import threading
import time
from urllib.parse import urlsplit, parse_qs, unquote

sys.path.insert(0, str(Path(__file__).resolve().parent))
from language import current as ui_language, tr, using
from metadata import Dump, ET, Support
import spreadsheet
import sheet_template
import templates
import dcs
import predefined
import exchange
import filter_criterion
import pictures
import scheduled_jobs
import xdto
import rights
import role_right_edits
import creation
from data_types import MissingTypeReference
import member_clipboard
import xml_conversion
import managed_forms
import choice_forms
import form_appearance
import form_clipboard
import form_commands
import form_controls
import form_elements
import form_rename
import form_resources
import form_titles
import extension_forms
import extension_fields
from extension_borrow import form_stamp, main_attribute_plan, missing_language
import attribute_removal
import attribute_rename
import breakpoints
import debug_agent
import debug_measures
import object_removal
import module_methods
import object_check
import module_slots
import bsl_definition
import usages
import tree_edits
import tree_properties
import subscriptions
import standalone
import configuration_validation
import stop_rules
from projects import Workspace, prefix, qualify
from sources import configuration_descriptor, encode_text
from storage import (checked, project_data, project_lock, publication_dir, publish_new, remember_source, root_key, temporary_directory,
                     workspace_path, workspace_scope, write_json)
import syntax_help
from platform1c import choose_path
from properties import clean_external_fields, configuration_changes, inspect_xml, translate_properties
from base_changes import PAGE
from bsl_service import project_files, project_module, search_code
from bsl_host import ElectronHost
from reader_core import SEARCH_WASM
import reader_processes
import ide_settings
import bsl_settings
import git_history
import git_restore
import object_clipboard
import project_writes
import subsystem_memberships
import git_workspace
import workspace_mcp
import mcp_proxy
from web_files import WEB, WebFileHandler


class Conflict(ValueError):
    pass


def revision(data):
    return hashlib.sha256(data).hexdigest()


def metadata_stamp(dump, rel):
    file = dump.path(rel)
    if file.suffix.lower() not in (".xml", ".bsl", ".bin", ".txt", ".html"):
        raise ValueError(tr("Ожидается файл, который открывается в редакторе"))
    try:
        info = file.stat()
    except FileNotFoundError:
        return None
    # 原子替换可能保留大小和时间戳，文件标识也要参与版本判断。
    stamp = f"{info.st_ino}:{info.st_mtime_ns}:{info.st_size}"
    if rel.endswith("/Ext/Form.xml"):
        return form_stamp(dump, rel)
    if not dump.external and scheduled_jobs.matches(rel):
        stamp += "/" + str(metadata_stamp(dump, rel[:-4] + "/Ext/Schedule.xml"))
    if not dump.external and pictures.matches(rel):
        stamp += "/" + pictures.stamp(dump, rel)
    return stamp


def valid_pin(rel,workspace):
    try:
        dump,rel,_=workspace.resolve(rel)
        path = dump.path(rel)
        if rel.endswith(".bsl") and not path.exists():
            return bool(module_slots.missing(dump, rel))
        return path.is_file() or any(
            module.matches(path) and dump.path(module.owner_path(rel)).is_file()
            for module in (rights, predefined, exchange)
        )
    except (OSError, ValueError, ET.ParseError):
        return False


PIN_MODES = ('form','object','bsl','xml','sheet','dcs','predefined','rights','exchange','xdto','plaintext','html')
MAX_PINS = 512


def pin_record(entry):
    if not isinstance(entry, dict) or entry.get("mode") not in PIN_MODES:
        raise ValueError(tr("Неизвестный тип вкладки"))
    rel = entry.get("path")
    if not isinstance(rel, str) or not rel or Path(rel).is_absolute() or ".." in Path(rel).parts:
        raise ValueError(tr("Нужен путь внутри выгрузки"))
    return {"path": rel, "mode": entry["mode"]}


def read_pins(workspace, fallback=()):
    try:
        records = json.loads(checked(workspace.file.with_name("tabs.json")).read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        return list(fallback)
    if not isinstance(records, list):
        return list(fallback)
    pins = []
    # 单条损坏的记录不能让其余已固定的标签页消失，恢复时逐条校验且不回写。
    for entry in records[:MAX_PINS]:
        try:
            pin = pin_record(entry)
        except ValueError:
            continue
        if valid_pin(pin["path"], workspace):
            pins.append(pin)
    return pins


def write_pins(workspace, records):
    if not isinstance(records, list) or len(records) > MAX_PINS:
        raise ValueError(tr("Недопустимый список вкладок"))
    pins = [pin for pin in map(pin_record, records) if valid_pin(pin["path"], workspace)]
    write_json(workspace.file.with_name("tabs.json"), pins)
    return {"count": len(pins)}


def session_tab(entry, workspace=None):
    tab = pin_record(entry)
    for key in ("title", "kind"):
        if not isinstance(entry.get(key), str) or not entry[key]:
            raise ValueError(tr("Неверная запись вкладки"))
        tab[key] = entry[key]
    if entry.get("pinned") is True:
        tab["pinned"] = True
    if workspace is not None:
        module = entry.get("module")
        if isinstance(module, str) and module.endswith(".bsl") and valid_pin(module, workspace):
            tab["module"] = module
    elif "module" in entry:
        tab["module"] = pin_record(dict(path=entry["module"], mode="bsl"))["path"]
    return tab


def read_session(workspace):
    try:
        data = json.loads(checked(workspace.file.with_name("session.json")).read_text("utf-8"))
        if not isinstance(data, dict) or not isinstance(data.get("tabs"), list) or type(data.get("active")) is not int:
            raise ValueError
    except (OSError, ValueError, RecursionError):
        return {"pins": read_pins(workspace)}
    tabs = []
    for entry in data["tabs"][:MAX_PINS]:
        # Preserve distances from the selection even when several neighbours disappeared.
        tabs.append(None)
        try:
            tab = session_tab(entry, workspace)
        except ValueError:
            continue
        paths = [tab["path"]]
        if tab["mode"] == "form":
            paths.append(tab["path"][:-4] + "/Ext/Form.xml")
        if all(valid_pin(path, workspace) for path in paths):
            tabs[-1] = tab
    result = {"tabs": tabs, "active": data["active"]}
    # Older versions update only tabs.json. An explicit empty list unpins all tabs.
    saved = [pin_record(t) for t in tabs if t and t.get("pinned")]
    pins = read_pins(workspace, saved)
    if pins != saved:
        result["pins"] = pins
    return result


def write_session(workspace, body):
    records, active, stamp = body.get("tabs"), body.get("active"), body.get("stamp")
    if (not isinstance(records, list) or len(records) > MAX_PINS
            or type(active) is not int or type(stamp) is not int):
        raise ValueError(tr("Недопустимый список вкладок"))
    # A final keepalive request can overtake an earlier save under the writer lock.
    if stamp < getattr(workspace, "tab_stamp", 0):
        return {"saved": False}
    tabs = list(map(session_tab, records))
    pins = [pin_record(t) for t in tabs if t.get("pinned")]
    if pins != read_pins(workspace):
        write_pins(workspace, pins)
    write_json(workspace.file.with_name("session.json"), dict(tabs=tabs, active=active))
    workspace.tab_stamp = stamp
    return {"saved": True}


def layout_panels(nodes, version, depth=0):
    if not isinstance(nodes, list) or len(nodes) > 128 or depth > 32:
        raise ValueError(tr('Неверное расположение панелей'))
    for node in nodes:
        if version == 1:
            yield node
        elif (not isinstance(node, dict) or type(node.get('weight')) is not int
              or not 1 <= node['weight'] <= 1000000):
            raise ValueError(tr('Неверная группа панелей'))
        elif version == 3 and set(node) == {'axis', 'children', 'weight'}:
            if node['axis'] not in ('x', 'y') or not isinstance(node['children'], list) or len(node['children']) < 2:
                raise ValueError(tr('Неверная группа панелей'))
            yield from layout_panels(node['children'], version, depth + 1)
        elif (set(node) == {'tabs', 'active', 'weight'} and isinstance(node['tabs'], list)
              and 1 <= len(node['tabs']) <= 128 and node['active'] in node['tabs']):
            yield from node['tabs']
        else:
            raise ValueError(tr('Неверная группа панелей'))


def validate_layout(data, nested=False):
    edges = {'top', 'bottom', 'left', 'right'}
    splits = {'form', 'preview', 'fields', 'common', 'role'}
    optional = {'visible', 'inspector'} if nested else {'visible', 'inspector', 'perspectives', 'changedOnly', 'linkWithEditor'}
    if isinstance(data, dict) and data.get('version') == 3:
        optional.add('autoHide')
        if not nested:
            optional.add('named')
    if (not isinstance(data, dict) or set(data) - optional != {'version', 'docks', 'sizes', 'flipped'}
            or type(data['version']) is not int or data['version'] not in (1, 2, 3)):
        raise ValueError(tr('Неизвестный формат расположения панелей'))
    docks, sizes, flipped = data['docks'], data['sizes'], data['flipped']
    if (not isinstance(docks, dict) or set(docks) != edges
            or any(not isinstance(ids, list) for ids in docks.values())):
        raise ValueError(tr('Неверное расположение панелей'))
    panels = []
    for nodes in docks.values():
        for key in layout_panels(nodes, data['version']):
            if len(panels) >= 128:
                raise ValueError(tr('Неверный состав панелей'))
            panels.append(key)
    if (not 1 <= len(panels) <= 128
            or any(not isinstance(key, str) or not re.fullmatch(r'[A-Za-z][A-Za-z0-9_-]{0,63}', key)
                   for key in panels)
            or len(set(panels)) != len(panels)):
        raise ValueError(tr('Неверный состав панелей'))
    visible = data.get('visible', [])
    if not isinstance(visible, list) or len(visible) > 128 or any(
            not isinstance(key, str) or not re.fullmatch(r'[A-Za-z][A-Za-z0-9_-]{0,63}', key) for key in visible):
        raise ValueError(tr('Неверная видимость панелей'))
    if type(data.get('inspector', True)) is not bool:
        raise ValueError(tr('Неверная видимость структуры модуля'))
    auto = data.get('autoHide', [])
    if (not isinstance(auto, list) or len(auto) > len(panels) or any(key not in panels for key in auto)
            or len(set(auto)) != len(auto)):
        raise ValueError(tr('Неверная видимость панелей'))
    if not nested:
        if type(data.get('linkWithEditor', False)) is not bool:
            raise ValueError(tr('Неверное расположение панелей'))
        if type(data.get('changedOnly', False)) is not bool:
            raise ValueError(tr('Неверный отбор изменений Git'))
        perspectives = data.get('perspectives', {})
        if not isinstance(perspectives, dict) or not perspectives.keys() <= {'debug', 'git'}:
            raise ValueError(tr('Неизвестная перспектива'))
        for layout in perspectives.values():
            validate_layout(layout, nested=True)
        named = data.get('named', [])
        if not isinstance(named, list) or len(named) > 30:
            raise ValueError(tr('Неверное расположение панелей'))
        seen = set()
        for entry in named:
            if not isinstance(entry, dict) or set(entry) != {'name', 'perspective', 'layout'}:
                raise ValueError(tr('Неверное расположение панелей'))
            name, perspective = entry['name'], entry['perspective']
            if (perspective not in ('development', 'debug', 'git') or not isinstance(name, str)
                    or not 1 <= len(name) <= 64 or name != name.strip() or not name.isprintable()
                    or (perspective, name) in seen):
                raise ValueError(tr('Неверное расположение панелей'))
            seen.add((perspective, name))
            validate_layout(entry['layout'], nested=True)
    if (not isinstance(sizes, dict) or not sizes.keys() <= edges | splits
            or any(type(v) is not int or not (22 <= v <= 78 if k in splits else 1 <= v <= 32768)
                   for k, v in sizes.items())):
        raise ValueError(tr('Неверные размеры панелей'))
    if (not isinstance(flipped, list) or not set(flipped) <= splits
            or len(set(flipped)) != len(flipped)):
        raise ValueError(tr('Неверный порядок панелей'))
    return data


def read_layout(workspace):
    try:
        return validate_layout(json.loads(checked(workspace.file.with_name('layout.json')).read_text('utf8')))
    except (OSError, ValueError, TypeError, RecursionError):
        return None


def document(dump, rel, raw, *, renames=(), copied=None, form_paths=None, defer_bases=False):
    data=dump.support
    mode,uid=dump.permission(rel,raw,data)
    doc = dict(revision=revision(raw),support=mode,supportId=uid)
    if rel.lower().endswith('.bsl'):
        doc['text'] = raw.decode('utf-8-sig')
        doc['moduleEvents'] = module_slots.events(rel)
    elif spreadsheet.is_template(Path(rel)):
        schema = dcs.read(raw)
        if schema is None:
            doc['sheet'] = spreadsheet.project(raw, min_rows=spreadsheet.EDITOR_ROWS)
            doc['sheet']['styleColors'] = dump.preview_colors(
                fmt[key] for fmt in doc['sheet']['formats']
                for key in ('textColor', 'backColor', 'borderColor') if key in fmt)
        else:
            doc['schema'] = schema
    else:
        languages = form_titles.languages(dump, raw) if rel.replace("\\", "/").endswith("/Ext/Form.xml") else {}
        doc.update(inspect_xml(raw, title_languages=languages))
        if languages:
            doc["titleLanguages"] = languages
        data.annotate(doc['nodes'],mode)
        if not dump.external and doc['nodes'][0]['kind'] == 'EventSubscription':
            doc['subscriptionTypes'] = subscriptions.source_types()
        if not dump.external and doc['nodes'][0]['kind'] == 'WebService':
            doc['webService'] = xdto.PackageIndex(dump).service_options(doc['nodes'][0]['props'])
        if not dump.external and doc['nodes'][0]['kind'] == 'CommonPicture' and pictures.matches(rel):
            doc['picture'] = pictures.read(dump, rel)
        if not dump.external and doc['nodes'][0]['kind'] == 'ScheduledJob' and scheduled_jobs.matches(rel):
            doc['schedule'] = scheduled_jobs.read(dump, rel)
        if 'Form' in creation.SEPARATE.get(doc['nodes'][0]['kind'], ()):
            owner = creation.xml(raw)[0]
            slots = managed_forms.default_slots_by_purpose(owner)
            doc['formSlots'] = list(dict.fromkeys(slots.values()))
            doc['formSlotsByPurpose'] = slots
            if owner.findtext("Properties/ObjectBelonging") == "Adopted":
                base = getattr(dump, "base_dump", None)
                original = base.preview_object(owner.findtext("Properties/Name"), owner.tag) if base else None
                # Do not suggest overriding an inherited setting if the base isn't available.
                doc['inheritedFormDefaults'] = [
                    key for key in doc['formSlots'] if original is None or original.findtext("Properties/" + key)
                ]
        if rel.replace('\\','/').endswith('/Ext/Form.xml'):
            doc['stamp'] = metadata_stamp(dump, rel)
            doc['canRemoveFormItems'] = True
            doc['canCopyFormGroup'] = True
            doc['formPaths'] = form_elements.paths(dump, rel, raw) if form_paths is None else form_paths
            doc['formElementKinds'] = form_controls.KINDS
            if not dump.external and re.fullmatch(r"Documents/[^/]+/Forms/[^/]+/Ext/Form\.xml", rel):
                doc['documentPurpose'] = managed_forms.document_purpose(raw, rel.split("/")[1])
            source = extension_forms.describe(dump, rel, raw, doc)
            import form_preview
            doc["formPreview"] = form_preview.describe(dump, rel, raw)
            if source:
                doc["formPreview"]["base"] = source[1].decode("utf-8-sig")
            doc['appearanceRules'] = form_appearance.describe(raw, source)
            doc['layout'] = dump.form(rel, raw, source=source, picture_sources=form_resources.picture_sources(renames),
                                      copied=copied, minimal=doc.get("extensionForm", {}).get("minimal", False),
                                      preview=doc["formPreview"], defer_bases=defer_bases)
            if b"Abs>" in raw and form_resources.valid_form(rel):
                doc["pictureStamps"] = form_resources.picture_stamps(dump.root, rel, raw)
            extension_fields.annotate(dump, source, raw, doc)
            form_elements.main_paths(dump, source, doc)
            form_controls.describe(doc)
            form_elements.describe_control_settings(dump, raw, doc)
            doc['bindingInfo'] = form_commands.describe(dump, rel, raw, revision, source)
        elif 'CHOICE' in managed_forms.purposes_for(doc['nodes'][0]['kind']):
            owner = creation.xml(raw)[0]
            doc['formFields'] = managed_forms.wizard_fields(owner, dump)
            doc['optionalChoiceFields'] = choice_forms.optional_fields(owner)
            if owner.tag == 'Catalog':
                doc['catalogFields'] = doc['formFields']['OBJECT']
    if "nodes" in doc:
        translate_properties(doc["nodes"])
    return doc


def save_support(dump, body, folder=None):
    data=dump.support
    path=dump.support_path
    conflict=tr('Правила поддержки изменились на диске. Перечитайте выгрузку.')
    if data.revision!=body.get('revision'):
        raise Conflict(conflict)
    enable=body.get('action')=='enableEditing'
    if enable:
        if set(body)-{'objects'}!={'revision','action'} or folder is None or dump.external:
            raise ValueError(tr('Включение изменений выполняется отдельно от настройки правил поставки'))
        def configuration_id():
            cfg,_=configuration_descriptor(dump.root)
            return cfg.get('uuid','').lower()

        root_id=configuration_id()
        updated=data.enable_editing(root_id,body.get('objects',0))
    else:
        if set(body) - {'revision','changes','locked'} or ('locked' in body and body['locked'] is not data.locked):
            raise ValueError(tr('Редактор правил не меняет состояние конфигурации и место хранения поставщика'))
        updated=data.rewrite(body.get('changes'))
    if path.resolve()!=path or path.stat().st_nlink!=1 or path.read_bytes()!=data.raw:
        raise Conflict(conflict)
    if updated==data.raw:
        return data.summary()
    validated=Support(updated)
    backup=checked(project_data(dump.root)/'support'/(data.revision+'.bin'))
    backup.parent.mkdir(parents=True,exist_ok=True)
    if not backup.exists():
        with backup.open('xb') as f:
            f.write(data.raw)
            f.flush()
            os.fsync(f.fileno())
    if backup.read_bytes()!=data.raw:
        raise ValueError(tr('Не удалось проверить резервную копию поддержки'))
    if enable:
        cf=checked(path.parent/'ParentConfigurations'/(data.name+'.cf'))
        def prepare(file):
            standalone.prepare_supplier(folder,dump.root,data,file)
            if configuration_id()!=root_id:
                raise Conflict(tr('Во время проверки поставки изменилась конфигурация. Перечитайте выгрузку.'))

        if data.store_mode=='Self':
            if cf.exists():
                raise ValueError(tr("Файл поставщика уже существует. Перезапись запрещена: {str}", {'str': (str(cf))}))
            with temporary_directory(prefix="bt-delivery-") as staging:
                built=Path(staging)/cf.name
                prepare(built)
                checked(cf).parent.mkdir(exist_ok=True)
                # Publish only if absent. Roll back just the file created here.
                publish_new(built, cf)
                published = cf.stat()
                try:
                    replace_support(path,data,updated,conflict)
                except BaseException:
                    if cf.exists() and os.path.samestat(cf.stat(), published):
                        cf.unlink()
                    raise
        else:
            if not cf.is_file():
                raise ValueError(tr("Не найден файл поставщика: {str}", {'str': (str(cf))}))
            # ibcmd 读取 CF 可能更新访问时间，只有文件标识、大小和修改时间参与冲突检测。
            def supplier_stamp():
                info=checked(cf).stat()
                return info.st_ino,info.st_size,info.st_mtime_ns
            stamp=supplier_stamp()
            prepare(cf)
            if supplier_stamp()!=stamp:
                raise Conflict(tr('Файл поставщика изменился. Повторите операцию.'))
            replace_support(path,data,updated,conflict)
    else:
        replace_support(path,data,updated,conflict)
    result=dict(**validated.summary(),backup=str(backup))
    if enable:
        # 大型配置可能有十万条规则。只返回已解锁的记录，其余已映射对象仍是只读。
        result['editableModes']={uid:mode for uid in validated.rules if (mode:=validated.mode(uid))}
    return result


def replace_support(path,data,updated,conflict):
    with tempfile.NamedTemporaryFile(dir=publication_dir(path),prefix='.zcode-',delete=False) as f:
        tmp=Path(f.name)
    try:
        with tmp.open('wb') as f:
            f.write(updated)
            f.flush()
            os.fsync(f.fileno())
        shutil.copymode(path,tmp)
        if path.resolve()!=path or path.stat().st_nlink!=1 or path.read_bytes()!=data.raw or tmp.read_bytes()!=updated:
            raise Conflict(conflict)
        os.replace(tmp,path)
    finally:
        tmp.unlink(missing_ok=True)


def commit(dump, rel, path, raw, updated, data, conflict, owner=None, *, resolve=None):
    resolve = resolve or dump.path
    if raw == updated:
        return
    if raw is None:
        path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=publication_dir(path), prefix='.zcode-', delete=False) as temp:
        tmp = Path(temp.name)
    try:
        with tmp.open('wb') as file:
            file.write(updated)
            file.flush()
            os.fsync(file.fileno())
        if dump.support is not data or resolve(rel) != path:
            raise Conflict(conflict)
        if owner and (owner.owner.resolve() != owner.owner or owner.owner.read_bytes() != owner.source):
            raise Conflict(conflict)
        if raw is None:
            # Publish the complete first version only if another writer has not created it.
            try:
                os.link(tmp, path)
            except FileExistsError:
                raise Conflict(conflict) from None
        else:
            remember_source(dump.root, path, raw)
            shutil.copymode(path, tmp)
            def verify_target():
                if (dump.support is not data or resolve(rel) != path or path.read_bytes() != raw
                        or (owner and (owner.owner.resolve() != owner.owner or owner.owner.read_bytes() != owner.source))):
                    raise Conflict(conflict)
            creation.replace_checked(tmp, path, verify_target)
    finally:
        tmp.unlink(missing_ok=True)


def module_update(raw, body):
    if "method" in body:
        return module_methods.edit(raw, body["method"])
    text = body.get("text")
    if not isinstance(text, str) or "\x00" in text:
        raise ValueError(tr("Некорректный текст модуля"))
    # 新建空模块没有可继承的换行符，首次写入和平台导出都使用 CRLF。
    return encode_text(raw, text, empty_eol="\r\n", keep_lines=True), None


def read_only_message(rel):
    if rel.endswith("/Ext/Form.xml"):
        return tr("Объект не редактируется по правилам поддержки")
    if rel.endswith(".bsl"):
        return tr("По правилам поддержки модуль доступен только для чтения. Выберите модуль, который можно изменить.")
    return tr("Объект не редактируется по правилам поддержки. Выберите объект, который можно изменять.")


def save(dump, body, preview=False):
    rel = body.get('path')
    if not isinstance(rel, str) or not rel or Path(rel).is_absolute():
        raise ValueError(tr('Нужен относительный путь к существующему файлу'))
    if preview and "formContext" in body:
        import form_preview
        return form_preview.batch(dump, rel, body["formContext"])
    if "roleMatrix" in body:
        import role_matrix
        return role_matrix.process(dump, body, preview)
    sheet_owner = None
    if 'sheetChanges' in body:
        if preview or set(body) != {'path', 'revision', 'sheetChanges'}:
            raise ValueError(tr('Сохраните изменения табличного макета отдельно'))
        sheet_owner = sheet_template.Template(dump, rel)
    removals = body.get('removeFormItems', [])
    if 'removeFormItems' in body and (
            preview or not rel.endswith('/Ext/Form.xml') or not isinstance(removals, list)
            or not removals or not all(isinstance(v, str) for v in removals)
            or len(set(removals)) != len(removals)
            or 'formFields' in body or 'bindCommand' in body):
        raise ValueError(tr("Укажите элементы одной управляемой формы"))
    path = dump.path(rel)
    conflict = tr('Файл изменён на диске. Ваши правки сохранены во вкладке. Сверьте версии перед записью.')
    role_flags = "roleRightChanges" in body
    if role_flags:
        if (preview or dump.external or not rights.matches(Path(rel))
                or set(body) != {"path", "revision", "roleRightChanges"}):
            raise ValueError("Флаги прав сохраняются отдельно в карточке роли")
        conflict = "Файл прав изменён на диске. Перечитайте роль через get_role_rights и повторите с новой revision."
    memberships = 'subsystemMemberships' in body
    if memberships and (preview or dump.external or not rel.endswith(".xml") or rel.count("/") != 1
                        or set(body) - {"path", "revision", "changes", "orders", "structure",
                                        "subsystemMemberships", "schedule", "picture"}):
        raise ValueError(tr("Требуется карточка объекта конфигурации"))
    if "treeProperty" in body:
        if preview or set(body) - {"path", "treeProperty", "revision", "rows", "text"}:
            raise ValueError(tr("Свойства дерева сохраняются отдельно"))
        return tree_properties.Property(dump, rel, body["treeProperty"]).save(body, commit, conflict)
    if preview and path.suffix.lower() == ".bsl":
        conflict = tr("Модуль изменён на диске")
    if "method" in body:
        conflict = "Модуль изменён на диске, правка не записана. Прочитайте модуль заново и повторите с новой revision."
    if 'schedule' in body and (preview or dump.external or not scheduled_jobs.matches(rel)
                               or body.get('structure') or set(body) - {'path', 'revision', 'changes', 'orders', 'structure',
                                                                        'schedule', 'subsystemMemberships'}):
        raise ValueError(tr("Выберите регламентное задание"))
    resource = templates.resource(dump, rel)
    if resource:
        binary = resource.kind in templates.FILES
        key = "templateFile" if binary else "text"
        if preview or set(body) != {"path", "revision", key}:
            raise ValueError(tr("Неверные данные макета"))
        if not resource.mode:
            raise ValueError(resource.support.error or tr("Макет не редактируется по правилам поддержки"))
        if resource.revision(resource.raw) != body["revision"]:
            raise Conflict(tr("Макет изменён на диске. Откройте его заново перед заменой.") if binary else conflict)
        if binary:
            updated = body[key]
            templates.validate(resource.kind, updated)
        else:
            if not isinstance(body[key], str) or "\0" in body[key]:
                raise ValueError(tr("Некорректный текст макета"))
            updated = encode_text(resource.raw if resource.raw is not None else codecs.BOM_UTF8, body[key])
        commit(dump, rel, resource.path, resource.raw, updated, resource.support, conflict, resource)
        return resource.document(updated)
    if "templateFile" in body:
        raise ValueError(tr("Укажите файл макета"))
    if 'picture' in body and (preview or dump.external or not pictures.matches(rel) or body.get('structure')):
        raise ValueError(tr("Выберите общую картинку"))
    if xdto.matches(Path(rel)):
        package = xdto.Package(dump, rel)
        if body.get("revision") != package.revision:
            raise Conflict(conflict)
        if preview:
            return package.check(body["changes"], body.get("export") is True)
        return package.save(body["changes"], commit, conflict)
    if rights.matches(Path(rel)) or predefined.matches(path) or exchange.matches(Path(rel)):
        if preview or body.get('structure'):
            raise ValueError(tr('Требуется описание объекта'))
        if exchange.matches(Path(rel)):
            model = exchange.ExchangeContent(dump, rel)
        elif rights.matches(Path(rel)):
            model = rights.Rights(dump, rel)
        else:
            model = predefined.Predefined(dump, rel)
        if not model.mode:
            raise ValueError(model.support.error or read_only_message(rel))
        raw = model.raw
        if body.get('revision') != model.revision(raw):
            raise Conflict(conflict)
        if raw is not None and path.stat().st_nlink != 1:
            raise ValueError(tr('Файл является ссылкой'))
        if role_flags:
            result = role_right_edits.patch(model, body["roleRightChanges"])
        else:
            result = model.patch(body['changes']['rows'] if isinstance(model, predefined.Predefined) else body['changes'])
        commit(dump, rel, path, raw, model.raw, model.support, conflict, model)
        return result
    if not path.exists() and rel.endswith(".bsl") and not preview:
        expected = module_slots.missing(dump, rel)
        if expected != body.get("revision"):
            raise Conflict(conflict)
        data = dump.support
        if not dump.permission(rel, None, data)[0]:
            raise ValueError(read_only_message(rel))
        updated, lines = module_update(codecs.BOM_UTF8, body)
        commit(dump, rel, path, None, updated, data, conflict)
        return dict(document(dump, rel, updated), **({"method": lines} if lines else {}))
    if not path.is_file() or path != dump.root / rel or path.stat().st_nlink != 1:
        raise ValueError(tr('Файл отсутствует или является ссылкой'))
    raw = path.read_bytes()
    data=dump.support
    mode,_=dump.permission(rel,raw,data)
    if body.get('revision') != revision(raw):
        raise Conflict(conflict)
    if preview and ("copyItems" in body or "listReference" in body or body.get("appearanceDraft") or body.get("renderDraft")):
        if not rel.endswith("/Ext/Form.xml"):
            raise Conflict(conflict)
        renames, copied = [], {}
        available = None
        if body.get("structure"):
            raw, _, available = form_elements.project(dump, rel, raw, body["structure"], body.get("ownerDraft"),
                                              data, mode, renames, copied)
        if "listReference" in body:
            fields = form_elements.list_reference(dump, rel, raw, body.get("ownerDraft"), body["listReference"], available)
            return {"fields": fields}
        removed = body.get("removed", [])
        extension_forms.check_items(raw, removed, None)
        raw = attribute_removal.checked_patch(raw, body.get("changes", {}), body.get("orders", {}), data, mode,
                                              removed, dump=dump)
        if body.get("renderDraft"):
            return {"xml": raw.decode("utf-8-sig")}
        if body.get("appearanceDraft"):
            source = extension_forms.original(dump, rel) if b"<BaseForm" in raw else None
            fields = form_elements.appearance_fields(dump, rel, raw, body.get("ownerDraft"), source)
            names = [n["name"] for n in inspect_xml(raw)["nodes"] if n.get("orderGroup")]
            if source:
                names.extend(n["name"] for n in inspect_xml(source[1])["nodes"] if n.get("orderGroup"))
            return dict(appearanceRules=form_appearance.describe(raw, source, fields), paths=fields,
                        names=list(dict.fromkeys(names)))
        return form_clipboard.copy_items(dump, rel, raw, body["copyItems"], renames, copied)
    if preview and "copyMembers" in body:
        creation.owner_chain(dump, rel)
        if body.get("structure"):
            raw = creation.project(dump, raw, body["structure"], data, mode, rel)
        if body.get("changes"):
            raw = attribute_removal.checked_patch(raw, body["changes"], {}, data, mode)
        return member_clipboard.copy_members(dump, rel, raw, body["copyMembers"])
    if not mode:
        raise ValueError(data.error or read_only_message(rel))
    if (preview and spreadsheet.is_template(path) and set(body) == {"path", "revision", "changes"}
            and isinstance(body["changes"], dict) and "shifts" in body["changes"]):
        updated = spreadsheet.patch(raw, body["changes"], dump)
        return dict(sheet=document(dump, rel, updated)["sheet"], revision=revision(raw))
    if sheet_owner is not None:
        updated = sheet_template.patch(raw, body['sheetChanges'], dump)
        commit(dump, rel, path, raw, updated, data, conflict, sheet_owner)
        return dict(revision=revision(updated), changed=updated != raw)
    if 'configurationProperties' in body:
        body = dict(body, changes=configuration_changes(raw, body['configurationProperties']))
    if "copyFormGroup" in body:
        if preview or not rel.endswith("/Ext/Form.xml") or set(body) != {"path", "revision", "copyFormGroup"}:
            raise ValueError("Копирование группы сохраняется отдельным изменением управляемой формы")
        step = form_clipboard.group_step(dump, rel, raw, body["copyFormGroup"])
        body = {"path": rel, "revision": body["revision"], "changes": {}, "structure": {"formSteps": [step]}}
    if preview and path.suffix.lower() == ".bsl" and set(body) == {"path", "revision"}:
        return document(dump, rel, raw)
    if 'bindCommand' in body:
        if preview or set(body) - {"path", "revision", "bindCommand"}:
            raise ValueError(tr("Сначала сохраните форму"))
        result = form_commands.save(dump, rel, raw, body["bindCommand"], data, revision, document, commit, conflict)
        result["stamp"] = metadata_stamp(dump, rel)
        if "title" in body["bindCommand"]:
            result.update(missing_language(dump))
        return result
    added_name = method_lines = adoption = None
    renames, copied = [], {}
    skipped = []
    if rel.endswith('/Ext/Form.xml') and (preview or body.get('structure')):
        if "formFields" in body:
            raise ValueError(tr("Сначала сохраните изменения формы"))
        projected, added_name, available = form_elements.project(
            dump, rel, raw, body.get("structure"), body.get('ownerDraft') if preview else None, data, mode, renames, copied)
        if renames:
            module = form_rename.module_edits(dump, rel, renames, data, revision, preview, skipped,
                                            form_revision=body["revision"], conflict=Conflict)
        steps = body["structure"]["formSteps"]
        # 只验证最终绑定。撤销或再次选择后，早先的过程可能已经从模块中删除。
        if not preview:
            handlers = {s["editCommand"]["name"]: s["editCommand"].get("handler") for s in steps if "editCommand" in s}
            if any(handlers.values()):
                source = form_commands.module(dump, rel)[2]
                for handler in filter(None, handlers.values()):
                    form_commands.handler_source(source, handler, False, "НаКлиенте", "Команда")
        main = next((s["borrowMain"] for s in (steps[-1:] if preview else steps) if "borrowMain" in s), None)
        if main:
            adoption = main_attribute_plan(extension_forms.original(dump, rel)[0], dump, rel, main)
        if preview:
            if adoption:
                # A missing dependency must be named before the user gets the draft.
                adoption.publish(preview=True)
            result = document(dump, rel, projected, renames=renames, copied=copied, form_paths=available)
            element = body["structure"]["formSteps"][-1].get("element", {})
            if "clearedHandlers" in element:
                result["clearedHandlers"] = element["clearedHandlers"]
            if renames and isinstance(module, dict):
                result["renameReview"] = module
            result.update(revision=revision(raw), previewRevision=result["revision"], addedElement=added_name)
            return result
    elif 'formFields' in body:
        parts = Path(rel).parts
        if (preview or body.get('structure') or body.get('orders') or body.get('changes')
                or len(parts) != 6 or parts[0] != "Catalogs" or parts[2] != "Forms"
                or parts[-2:] != ("Ext", "Form.xml")):
            raise ValueError(tr("Требуется сохранённая форма элемента справочника"))
        descriptor = "/".join(parts[:4]) + ".xml"
        creation.owner_chain(dump, descriptor)
        owner = creation.xml(dump.path("Catalogs/" + parts[1] + ".xml"))[0]
        projected = managed_forms.place_fields(raw, owner, body["formFields"])
    elif preview or body.get('structure'):
        if path.suffix.lower()!='.xml' or spreadsheet.is_template(path):
            raise ValueError(tr('Требуется описание объекта'))
        cleared = {}
        projected = creation.project(dump, raw, body["structure"], data, mode, rel, verify=not preview, cleared=cleared)
        if preview:
            result=document(dump,rel,projected)
            result['revision']=revision(raw)
            if cleared:
                result["cleared"] = cleared
            if body.get("includeChildren") and rel != "Configuration.xml":
                result["draftChildren"] = dump.children(rel, projected)
                if body.get("includeOriginal"):
                    result["originalChildren"] = dump.children(rel, raw)
            return result
    else:
        projected=raw
    if path.suffix.lower() == '.bsl':
        updated, method_lines = module_update(raw, body)
    elif spreadsheet.is_template(path):
        changes = body.get('changes')
        updated = dcs.patch(raw, changes) if dcs.read(raw) is not None else spreadsheet.patch(raw, changes, dump)
    else:
        if removals or "moveFormItem" in body:
            extension_forms.check_items(projected, removals, body.get("moveFormItem"))
        updated = attribute_removal.checked_patch(projected, body.get("changes"), body.get("orders", {}),
                                                  data, mode, removals, dump=dump)
        if rel == dump.external:
            updated = clean_external_fields(raw, updated)
        if isinstance(body.get("structure"), dict):
            updated = creation.attribute_order(updated, body["structure"], raw)
    if path.suffix.lower() == '.xml':
        creation.check_line_numbers(dump, raw, updated)
    # Re-read the projected model before committing, including the form layout.
    result = document(dump, rel, updated, renames=renames, copied=copied)
    if "layout" in result and getattr(dump, "base_dump", None) and b"<Title" in updated:
        def captions(content):
            return [p.text for p in creation.xml(content).findall(".//Title/item/content") if p.text]

        if captions(updated) != captions(raw):
            result.update(missing_language(dump))
    if skipped:
        result["skippedReferences"] = skipped
    if method_lines:
        result["method"] = method_lines
    if added_name:
        result['addedElement'] = added_name
    # 同一份 XML 同时生成属性和导航节点，避免重排后用旧位置打开相邻的字段。
    if "nodes" in result and "layout" not in result and rel != "Configuration.xml":
        result["children"] = dump.children(rel, updated)
    if memberships:
        resources = []
        if 'schedule' in body:
            result['schedule'], schedule = scheduled_jobs.publication(dump, rel, raw, body['schedule'], Conflict, conflict)
            resources.append(schedule)
        elif 'picture' in body:
            result['picture'], resources = pictures.publication(dump, rel, raw, body['picture'], Conflict, conflict)
        try:
            result['subsystemsChanged'] = subsystem_memberships.publish(
                dump, rel, raw, updated, body['subsystemMemberships'], data, resources)
        except project_writes.Changed as error:
            raise Conflict(tr("{error} Ваши правки сохранены во вкладке.", {"error": error})) from error
        if 'schedule' in body:
            result["children"] = dump.children(rel, updated)
    elif 'schedule' in body:
        result['schedule'] = scheduled_jobs.publish(dump, rel, raw, updated, body['schedule'], data, commit, Conflict, conflict)
        result["children"] = dump.children(rel, updated)
    elif 'picture' in body:
        result['picture'] = pictures.publish(dump, rel, raw, updated, body['picture'], data, commit, Conflict, conflict)
    else:
        resources = nullcontext()
        if copied or renames or ("layout" in result and b"Abs>" in raw and raw != updated and form_resources.valid_form(rel)):
            resources = form_resources.replace_pictures(dump.root, rel, raw, updated, body.get("pictureStamps"), Conflict, renames, copied)
        with resources:
            if (renames or copied) and "pictureStamps" in result:
                result["pictureStamps"] = form_resources.picture_stamps(dump.root, rel, updated)
            if adoption:
                pairs = [(rel, raw, updated)]
                if renames:
                    pairs.append((module[0], *module[2:]))
                for name, old, new in pairs:
                    adoption.current(name)
                    if adoption.original[name] != old:
                        raise Conflict(conflict)
                    if new is not None:
                        adoption.files[name] = new
                try:
                    paths = adoption.publish(held=True)
                except project_writes.Changed as error:
                    raise Conflict(conflict) from error
                # The fields of the object are in the extension only now.
                result.update(document(dump, rel, updated), paths=paths, **adoption.list_warning())
            elif renames:
                form_commands.commit_pair(dump, rel, raw, updated, module, data, commit, conflict)
                if "bindingInfo" in result and module[3] is not None:
                    result["bindingInfo"]["moduleRevision"] = revision(module[3])
            else:
                commit(dump, rel, path, raw, updated, data, conflict)
    if "nodes" in result:
        # Atomic replacement changes the file identity after document() has validated the XML.
        result["stamp"] = metadata_stamp(dump, rel)
    return result


def request_language(method):
    def dispatch(self):
        if not self.path.startswith("/api/"):
            return method(self)
        # The first MCP request fetches the workspace key. All subsequent calls carry it.
        agent = "X-Better-Tools-Workspace" in self.headers or urlsplit(self.path).path == "/api/mcp"
        lang = "ru" if agent else self.headers.get("X-Better-Tools-Language")
        if lang not in ("ru", "en"):
            lang = ide_settings.request_language(self.server.workspace, self.preferred_language())
        with using(lang):
            return method(self)
    return dispatch


class Handler(WebFileHandler):
    def handle(self):
        with workspace_scope(self.server.workspace):
            super().handle()

    def log_message(self,*args):
        pass

    def local(self):
        if 'X-Better-Tools-Workspace' in self.headers and (
                not self.server.mcp_enabled or self.headers['X-Better-Tools-Workspace'] != self.server.workspace_key):
            return False
        return (self.headers.get('Host') == f'127.0.0.1:{self.server.server_port}'
                and self.headers.get('Sec-Fetch-Site') not in ('cross-site','same-site'))

    def gone(self):
        """The page has closed the connection, so nobody waits for the answer."""
        try:
            return bool(select.select([self.connection], [], [], 0)[0]) and not self.connection.recv(1, socket.MSG_PEEK)
        except OSError:
            return True

    def failure(self, exc, status=400, message=None):
        route = urlsplit(self.path).path
        message = message or str(exc)
        if route.startswith('/api/') and route not in ('/api/events', '/api/debug'):
            self.server.workspace.events.failure(route, status, exc, message)
        details = {'missingTypeReference': exc.fqn} if isinstance(exc, MissingTypeReference) else {}
        self.reply({'error': message, **details}, status)

    def api(self,path,rel):
        workspace=self.server.workspace
        if path == '/api/workspace':
            return workspace.view()
        if path == '/api/module-projects':
            # Name resolution needs no Git probes, platform settings or database list.
            with workspace.guard:
                return [dict(id=p["id"], label=p["label"], kind=p["kind"], prefix=prefix(p["id"]))
                        for p in workspace.state["projects"]]
        if path in ('/api/workspaces', '/api/current-workspace') and 'X-Better-Tools-Workspace' in self.headers:
            root = Path(workspace.state["workspacePath"])
            return workspace_mcp.workspaces(root) if path == '/api/workspaces' else workspace_mcp.current_workspace(root)
        if path=='/api/mcp':
            if not self.server.mcp_enabled:
                raise ValueError(tr("MCP отключён в настройках рабочей области."))
            return workspace_mcp.client_config(Path(workspace.state["workspacePath"]), self.server.server_port)
        if path=='/api/compare-progress':
            return workspace.compare_progress or {}
        if path=='/api/progress':
            return workspace.progress()
        if path=='/api/external-build':
            return workspace.external_build_status(rel)
        if path=='/api/session':
            return read_session(workspace)
        if path=='/api/pins':
            return read_pins(workspace)
        if path=='/api/breakpoints':
            return dict(breakpoints.load(workspace), **stop_rules.load(workspace))
        if path=='/api/ide-settings':
            return ide_settings.load(workspace)
        if path=='/api/layout':
            return read_layout(workspace)
        dump,rel,scope=workspace.resolve(rel or 'Configuration.xml')
        result=self.query(dump,path,rel)
        if path in ('/api/text','/api/metadata','/api/support'):
            return result
        return qualify(result,scope)

    def query(self,dump,path,rel):
        if path=='/api/metadata':
            return creation.catalog(dump)
        if path=='/api/metadata-choices':
            return creation.choice_catalog(dump)
        if path=='/api/modules':
            return sorted(project_files(dump, include_form_slots=True, include_locked=True,
                                        skip=self.server.workspace.nested(dump)))
        if path=='/api/subscription-modules':
            return subscriptions.modules(dump, rel)
        if path=='/api/job-modules':
            return subscriptions.modules(dump, rel, writable=False)
        if path=='/api/tree':
            stamp = metadata_stamp(dump, rel)
            return dict(dump.tree(), stamp=stamp)
        if path=='/api/branch':
            return dict(stamp=metadata_stamp(dump, rel), children=dump.children(rel))
        if path=='/api/support':
            return dump.support_details()
        if path=='/api/subsystems':
            return dump.subsystems()
        if path=='/api/subsystem-memberships':
            return subsystem_memberships.read(dump, rel)
        if path=='/api/common-attributes':
            return dump.common_attributes(rel)
        if path.startswith('/api/relations/'):
            return dump.relations(rel,path.removeprefix('/api/relations/'))
        if path.startswith('/api/tree-property/'):
            return tree_properties.Property(dump, rel, path.removeprefix('/api/tree-property/')).data
        if path=='/api/tree-fields':
            return tree_properties.tables(creation.xml(dump.path(rel))[0])
        if path.startswith('/api/tree-links/'):
            return tree_edits.links(dump, rel, path.removeprefix('/api/tree-links/'))
        if path=='/api/children':
            return dump.children(rel)
        if path=='/api/form':
            return dump.form(rel)
        if path=='/api/text':
            return dump.path(rel).read_text(encoding='utf-8-sig')
        if path=='/api/rights-fields':
            return rights.fields(dump,rel)
        if path == '/api/module' or (path == '/api/document' and rel.lower().endswith('.bsl')):
            file = (project_module(dump, rel, skip=self.server.workspace.nested(dump))
                    if path == '/api/module' else dump.path(rel))
            if rel.endswith(".bsl") and not file.exists():
                key = module_slots.missing(dump, rel)
                return dict(document(dump, rel, b""), revision=key, missing=True)
            return document(dump, rel, file.read_bytes())
        if path=='/api/document':
            resource = templates.resource(dump, rel)
            if resource:
                return resource.document(resource.raw)
            if xdto.matches(Path(rel)):
                return xdto.Package(dump, rel).document()
            if rights.matches(Path(rel)):
                return rights.Rights(dump,rel).document()
            if predefined.matches(Path(rel)):
                return predefined.Predefined(dump, rel).document()
            if exchange.matches(Path(rel)):
                return exchange.ExchangeContent(dump, rel).document()
            raw = dump.path(rel).read_bytes()
            mode = getattr(self, "headers", {}).get("X-Better-Tools-Form")
            if (rel.endswith("/Ext/Form.xml") and mode == "open-v1" and
                    (len(raw) >= 16 * 1024 or any(key in raw for key in
                     (b"<BaseForm", b"DocumentObject.", b"DynamicList", b"<MainAttribute>")))):
                import form_preview
                return form_preview.first_view(dump, rel, raw, revision(raw), metadata_stamp(dump, rel),
                                               catalog=self.headers.get("X-Better-Tools-Commands") == "candidate")
            if mode == "properties-v1" and rel.endswith("/Ext/Form.xml"):
                return document(dump, rel, raw, defer_bases=True)
            return document(dump, rel, raw)
        raise ValueError(tr('Нет такого запроса'))

    def start_stream(self, mime="application/x-ndjson; charset=utf-8"):
        self.send_response(200)
        self.send_header("Content-Type", mime)
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.end_headers()

    def check_objects(self, dump, targets):
        if not isinstance(targets, list) or not all(isinstance(name, str) for name in targets):
            raise ValueError(tr("Укажите список объектов."))

        def source_revision():
            guard = self.server.workspace.sources
            return (guard.token, guard.revision) if guard else None

        # 仅在请求期间保留索引。逐个发送结果，断开连接后不再检查下一个对象。
        try:
            self.start_stream()
            for result in object_check.scan(dump, targets, source_revision):
                self.wfile.write((json.dumps(result, ensure_ascii=False) + "\n").encode())
                if self.gone():
                    break
        except (ConnectionResetError, BrokenPipeError, ConnectionAbortedError):
            pass

    def search_panel(self, body, query, limit):
        workspace = self.server.workspace
        projects = body["projects"]
        drafts = body.get("drafts", {})
        if not isinstance(drafts, dict) or not all(isinstance(text, str) for text in drafts.values()):
            raise ValueError(tr("Проверьте тексты черновиков"))
        opened = body.get("opened")
        folder = body.get("folder", "")
        if (not isinstance(projects, list) or not all(isinstance(p, str) for p in projects)
                or not isinstance(folder, str) or len(query) > 512
                or opened is not None and (not isinstance(opened, list) or not all(isinstance(p, str) for p in opened))):
            raise ValueError(tr("Проверьте область поиска и длину строки (до 512 знаков)"))
        if opened is not None:
            opened = set(opened)
        self.start_stream()
        pending = []
        binaries = []
        scanned = missed = unavailable_count = count = 0
        last = last_check = time.monotonic()

        def publish(hit=None, *, checked=False, skipped=False, unavailable=False, **end):
            nonlocal scanned, missed, unavailable_count, last, last_check, count
            scanned += checked
            missed += skipped
            if unavailable:
                unavailable_count += 1
                binaries.append(unavailable)
            if hit:
                pending.append(hit)
                count += 1
            now = time.monotonic()
            flush = end or (hit and count == 1) or len(pending) + len(binaries) >= 40 or now - last >= 0.1
            if flush or now - last_check >= 0.025:
                if self.gone():
                    raise ConnectionAbortedError
                last_check = now
            if not flush:
                return
            packet = dict(results=pending, checked=scanned, skipped=missed, unavailable=unavailable_count,
                          binaries=binaries, **end)
            self.wfile.write((json.dumps(packet, ensure_ascii=False) + "\n").encode("utf-8", "backslashreplace"))
            pending.clear()
            binaries.clear()
            last = now

        try:
            truncated = False
            for address in dict.fromkeys(projects):
                before = missed
                try:
                    dump, _, scope = workspace.resolve(address)
                    result = search_code(dump, query, body.get("caseSensitive"), limit - count, workspace.nested(dump),
                                         panel=publish, scope=scope, folder=folder, opened=opened,
                                         whole_word=body.get("wholeWord"), drafts=drafts,
                                         busy=workspace.busy(scope[1:-1] if scope else "main"))
                except ConnectionError:
                    raise
                except (OSError, ValueError, ET.ParseError):
                    publish(failed=address)
                    continue
                if missed > before:
                    publish(failed=address)
                truncated = result["truncated"]
                if truncated:
                    break
            publish(done=True, truncated=truncated)
        except ConnectionError:
            pass  # The page stopped the search or started a new one.

    @request_language
    def do_POST(self):
        upload = (self.path in ("/api/create", "/api/save", "/api/bsl")
                  and self.headers.get_content_type() == "application/octet-stream")
        if (not self.local() or self.path not in ('/api/document','/api/workspace','/api/discover','/api/local-platform','/api/browse','/api/save','/api/preview','/api/metadata-stamps','/api/common-modules','/api/create','/api/search','/api/usages','/api/bsl-definition','/api/check-object','/api/attribute-usage','/api/object-usage','/api/remove-object','/api/validate','/api/convert-xml','/api/syntax-help','/api/bsl','/api/pins','/api/session','/api/breakpoints','/api/ide-settings','/api/bsl-settings','/api/theme','/api/language','/api/form-look','/api/toolbar','/api/server-calls','/api/git-colors','/api/git-tree','/api/layout','/api/support','/api/criterion-fields','/api/events','/api/debug','/api/git','/api/git-history','/api/objects',
                                                 '/api/mcp-proxy','/api/import-mode','/api/register-recorders','/api/attribute-rename-review','/api/attribute-rename','/api/validate-stop')
                or self.headers.get('Origin') != 'http://' + self.headers['Host']
                or self.headers.get('X-1C-Editor') != '1'
                or not upload and self.headers.get_content_type() != 'application/json'):
            self.send_error(403)
            return
        try:
            size=int(self.headers.get('Content-Length','0'))
            if self.path == '/api/events' and size > 64 * 1024:
                raise ValueError(tr('Слишком большая запись журнала'))
            if upload and self.path == "/api/bsl":
                self.reply(self.server.workspace.retry_analyzer(True, self.rfile, size))
                return
            if upload:
                body = templates.upload(self.rfile, size)
            else:
                if not 0 < size <= 32*1024*1024:
                    raise ValueError(tr('Размер запроса вне допустимых пределов (до 32 МБ)'))
                body=json.loads(self.rfile.read(size))
            if not isinstance(body,dict):
                raise ValueError(tr('Неверный формат запроса'))
            workspace=self.server.workspace
            if self.path == "/api/preview" and "formCommandStamps" in body:
                import form_preview
                with self.server.writer:
                    dump, rel, _ = workspace.resolve(body["path"])
                self.reply({"items": form_preview.command_stamps(dump, rel, body["formCommandStamps"])})
                return
            if self.path == "/api/mcp-proxy":
                agent = 'X-Better-Tools-Workspace' in self.headers
                if not self.server.mcp_enabled or agent:
                    self.send_error(403)
                    return
                try:
                    self.reply(self.server.proxy.control(body, self.server))
                except (OSError, ValueError) as exc:
                    self.reply({"error": str(exc)}, 400)
                return
            if self.path == "/api/preview" and body.get("formBases") is True:
                import form_preview
                with self.server.writer:
                    dump, rel, _ = workspace.resolve(body["path"])
                result = form_preview.bases(dump, rel, self.gone)
                if result is not None:
                    self.reply(result)
                return
            if self.path == '/api/register-recorders':
                fqns = body.get('objectFqns')
                if not isinstance(fqns, list) or not 1 <= len(fqns) <= 100 or not all(
                        isinstance(fqn, str) and 0 < len(fqn) <= 1024 for fqn in fqns):
                    raise ValueError('Укажите FQN регистров')
                with self.server.writer:
                    dump, _, _ = workspace.resolve(body.get('path', 'Configuration.xml'))
                    result = dump.register_recorders(fqns)
                self.reply(result)
                return
            if self.path == '/api/document':
                dump, body['path'], _ = workspace.resolve(body['path'])
                self.reply(sheet_template.read(dump, body, revision))
                return
            if self.path == '/api/git-tree':
                self.reply(git_workspace.navigator(workspace, body))
                return
            if self.path == '/api/git-history':
                # Reading the history never holds the lock of the editor.
                read = git_restore.plan if body.get("op") in ("restorePlan", "restorePair") else git_history.execute
                try:
                    result = read(workspace, body, self.gone)
                except git_workspace.Cancelled:
                    return
                self.reply(result)
                return
            if self.path == '/api/git':
                if body.get("op") in git_workspace.SERVICE:
                    body.pop("uiLanguage", None)
                    if ui_language.get() == "en":
                        body["uiLanguage"] = "en"
                if body.get("op") in ("fetch", "pull"):
                    self.reply(git_workspace.execute(workspace, body))
                    return
                # Amend takes the writer itself after it has checked the remote branches.
                if body.get("op") in ("blame", "historyOptions") or (
                        body.get("op") == "historyAction" and body.get("action") == "amend"):
                    try:
                        self.reply(git_workspace.execute(workspace, body, gone=self.gone))
                    except git_workspace.Cancelled:
                        pass
                    return
                if body.get("op") in ("connectProgress", "cancelConnect"):
                    transfer = workspace.git_transfer
                    self.reply(transfer.poll(body) if transfer else {})
                    return
                write = git_restore if body.get("op") in ("restoreCommit", "undoRestore") else git_workspace
                with self.server.writer:
                    result = write.execute(workspace, body)
                self.reply(result)
                return
            if self.path == '/api/debug':
                if body.get('op') == 'measures':
                    self.reply(debug_measures.command(workspace.runtime, body))
                    return
                if body.get('op') == 'agent':
                    self.reply(debug_agent.request(workspace, body))
                    return
                session = workspace.platform.debug_session
                if not session or session.done.is_set():
                    if body.get('op') == 'configure' and not body.get('session'):
                        self.reply(stop_rules.configure(workspace, None, body))
                        return
                    if body.get('op') != 'state':
                        raise ValueError(tr('Нет подключения к серверу отладки'))
                    self.reply({})
                else:
                    with session.lock:
                        # An agent sends its point under the same lock, after it has stored it.
                        if body.get('op') == 'points' and breakpoints.stale(workspace, body.get('page'), body.get('revision')):
                            # The page sends its points again with the change it has not seen.
                            body['op'] = 'state'
                        if body.get('op') == 'configure':
                            result = stop_rules.configure(workspace, session, body)
                        else:
                            result = session.command(body)
                    self.reply(result)
                return
            if self.path == '/api/events':
                workspace.events.renderer(body)
                self.reply({'accepted': True})
                return
            if self.path=='/api/discover':
                self.reply(workspace.discover(body))
                return
            if self.path == '/api/local-platform':
                from server_platform import local_version
                self.reply(dict(version=local_version(body["server"])))
                return
            if self.path=='/api/browse':
                self.reply(choose_path(body['mode']))
                return
            if self.path == '/api/criterion-fields':
                dump, rel, _ = workspace.resolve(body["path"])
                if dump.external or not re.fullmatch(r"FilterCriteria/\w+\.xml", rel):
                    raise ValueError(tr("Выберите критерий отбора"))
                creation.owner_chain(dump, rel)
                if revision(dump.path(rel).read_bytes()) != body["revision"]:
                    raise Conflict(tr("Критерий отбора изменён на диске. Обновите вкладку."))
                cfg = creation.xml(dump.path("Configuration.xml"))[0]
                refs = body.get("refs")
                if refs is not None and (not isinstance(refs, list) or not all(isinstance(r, str) for r in refs)):
                    raise ValueError(tr("Укажите список реквизитов"))
                self.reply(filter_criterion.candidates(dump, cfg, body["types"], None if refs is None else set(refs)))
                return
            if self.path in ('/api/attribute-usage', '/api/object-usage'):
                dump, body["path"], scope = workspace.resolve(body["path"])
                if self.path == '/api/object-usage' and body.get("searchOnly") is not True:
                    workspace.check_removal(dump, body["path"])
                payload = attribute_removal.review(dump, body, creation.project,
                                                   object_removal.ObjectTarget if self.path == '/api/object-usage' else None)
                self.reply(qualify(payload, scope))
                return
            if self.path=='/api/search':
                query = body.get("query")
                limit = body.get("limit", 100)
                if not isinstance(query, str) or not query or type(limit) is not int or not 1 <= limit <= 1000:
                    raise ValueError(tr("Укажите строку поиска и лимит от 1 до 1000"))
                if "projects" in body:
                    self.search_panel(body, query, limit)
                    return
                dump, _, _ = workspace.resolve(body.get('path', 'Configuration.xml'))
                self.reply(search_code(dump, query, body.get("caseSensitive"), limit, workspace.nested(dump)))
                return
            if self.path == '/api/validate' and body.get("action") == "status":
                self.reply(self.server.validations.status(body))
                return
            if self.path == '/api/validate' and body.get("checkModules") is True:
                job = self.server.validations.start(workspace, body)
                watch = body.get("action") == "start"
                try:
                    if watch:
                        # Send the ticket now. The open socket belongs to this MCP adapter.
                        self.start_stream()
                        self.wfile.write((json.dumps(job.status()) + "\n").encode())
                    while not job.done.wait(0.2):
                        if self.gone():
                            job.control.stop()
                            return
                    if not watch:
                        self.reply(job.status())
                except OSError:
                    job.control.stop()
                    raise
                return
            if self.path == '/api/validate-stop':
                self.reply(self.server.validations.stop(body["validationId"]))
                return
            if self.path == '/api/usages':
                self.reply(usages.request(workspace, body))
                return
            if self.path == '/api/bsl-definition':
                self.reply(bsl_definition.request(workspace, body))
                return
            if self.path == '/api/attribute-rename-review':
                self.reply(attribute_rename.run(workspace, body))
                return
            if self.path == '/api/check-object':
                if body.get("action") == "dcs-expression":
                    import dcs_expressions
                    self.reply(dcs_expressions.draft(body))
                    return
                dump, _, _ = workspace.resolve(body.get('path', 'Configuration.xml'))
                if body.get("ide") is True and "targets" in body:
                    self.check_objects(dump, body["targets"])
                else:
                    self.reply(object_check.check(dump, body))
                return
            if self.path == '/api/syntax-help':
                self.reply(syntax_help.request(workspace.platform, body))
                return
            if self.path=='/api/bsl':
                try:
                    if body.get("action") == "tabState":
                        self.server.modules.answer(body["check"], body["state"])
                        self.reply({})
                        return
                    dump,body['path'],scope=workspace.resolve(body.get('path','Configuration.xml'))
                    if body.get("action") in ("install", "retry"):
                        self.reply(workspace.retry_analyzer(body["action"] == "install"))
                        return
                    if (body.get("saved") or body.get("action") == "dependents") and any(
                            dump.path(body["path"]).is_relative_to(p) for p in workspace.nested(dump)):
                        raise ValueError("Модуль относится к другому проекту. Укажите в projectName его имя из list_projects.")
                    refresh = body.get("action") == "status" and body.get("refresh") is True
                    language=workspace.language(dump, refresh=refresh)
                    if body.get('action')!='close':
                        language.status()
                    result=language.assist(body)
                    if body.get("action") == "checkFile" and body.get("saved"):
                        digest = result.pop("textHash", None)
                        if not digest and self.server.modules.windows:
                            file = dump.path(body["path"])
                            if file.is_file():
                                digest = revision(file.read_text("utf-8-sig").encode())
                        result["tabs"] = self.server.modules.states(scope + body["path"], digest)
                        if result.get("state") == "missing" and os.environ.get("ONEC_NO_LSP"):
                            result["disabled"] = True
                    if scope and 'paths' in result:
                        result['paths'] = [scope + path for path in result['paths']]
                    self.reply(result)
                except (RuntimeError, OSError) as exc:
                    self.failure(exc, 503, tr('Сервер BSL не ответил'))
                return
            if self.path == '/api/workspace' and body.get('op') == 'unfinishedWrites':
                self.reply(dict(writes=project_writes.unfinished(workspace)))
                return
            # 取消不写入项目，不能在合并写锁后面等待。
            if self.path == '/api/workspace' and body.get('op') in ('stopOperation', 'listExtensions', 'cancelExtensionList', 'checkDatabase'):
                self.reply(workspace.change(body))
                return
            if self.path == '/api/workspace' and body.get('op') != 'finishWrite':
                agent = 'X-Better-Tools-Workspace' in self.headers
                if agent and body.get("op") in ("mcpOpen", "mcpRefresh"):
                    command = dict(refresh=True)
                    if body["op"] == "mcpOpen":
                        workspace.resolve(body["path"])
                        command = dict(path=body["path"])
                    windows = self.server.modules.workspace(workspace.state["revision"], **command)
                    self.reply(dict(windows=windows))
                    return
                payload = workspace.change(body, writer=self.server.writer)
                if agent and "projects" in payload and "revision" in payload:
                    self.server.modules.workspace(payload["revision"], projectId=payload.get("addedProjectId"))
                if not payload.get("missingBase") and not body.get("createBase"):
                    workspace.events.completed(self.path, body, payload)
                self.reply(payload)
                return
            with self.server.writer, ExitStack() as locks:
                if self.path == '/api/objects':
                    payload = object_clipboard.execute(workspace, body)
                elif self.path == '/api/attribute-rename':
                    payload = attribute_rename.run(workspace, body, apply=True)
                elif self.path in ('/api/metadata-stamps', '/api/common-modules'):
                    paths = body.get("paths")
                    if not isinstance(paths, list) or len(paths) > 128:
                        raise ValueError(tr("Ожидается до 128 путей метаданных"))
                    payload = {}
                    for address in paths:
                        dump, rel, _ = workspace.resolve(address)
                        stamp = metadata_stamp(dump, rel)
                        payload[address] = stamp if self.path == '/api/metadata-stamps' else dict(
                            subscriptions.execution(dump, rel), stamp=stamp)
                elif self.path == '/api/workspace' and body.get('op') == 'finishWrite':
                    payload = project_writes.finish(workspace, body)
                elif self.path == '/api/session':
                    payload=write_session(workspace, body)
                elif self.path == '/api/pins':
                    payload=write_pins(workspace,body.get('pins'))
                elif self.path == '/api/breakpoints':
                    payload = breakpoints.write(workspace, body)
                elif self.path == '/api/bsl-settings':
                    payload = bsl_settings.command(workspace, body)
                elif self.path == '/api/ide-settings':
                    payload = ide_settings.save(workspace, body.get('settings'))
                elif self.path == '/api/import-mode':
                    payload = ide_settings.import_mode(workspace, body)
                elif self.path == '/api/language':
                    payload = ide_settings.save_language(workspace, body.get('language'), self.preferred_language())
                elif self.path == '/api/theme':
                    payload = ide_settings.save_theme(workspace, body.get('theme'))
                elif self.path == '/api/form-look':
                    payload = ide_settings.save_form_look(workspace, body.get('formLook'))
                elif self.path == '/api/toolbar':
                    payload = ide_settings.save_toolbar(workspace, body.get('toolbar'), body.get('replace') is True)
                elif self.path == '/api/server-calls':
                    payload = ide_settings.save_server_calls(workspace, body.get('serverCalls'))
                elif self.path == '/api/git-colors':
                    payload = ide_settings.save_git_colors(workspace, body.get('gitColors'))
                elif self.path == '/api/layout':
                    write_json(workspace.file.with_name('layout.json'), validate_layout(body))
                    payload={'saved': True}
                else:
                    address=body['path'] if self.path in ('/api/save','/api/preview') else body.get('path','Configuration.xml')
                    if 'configurationProperties' in body or 'configurationProject' in body:
                        if (self.path != '/api/save' or address != 'Configuration.xml'
                                or set(body) != {'path', 'revision', 'configurationProject', 'configurationProperties'}):
                            raise ValueError('Требуется запись свойств основной конфигурации')
                        # 名称与写入在同一工作区写锁内检查，避免在检查之后切换项目。
                        projects = [p for p in workspace.state['projects'] if p['label'] == body['configurationProject']]
                        if len(projects) != 1 or projects[0]['id'] != 'main' or projects[0]['kind'] != 'configuration':
                            raise ValueError('Укажите однозначное имя основной конфигурации из list_projects в projectName')
                    dump,body['path'],scope=workspace.resolve(address)
                    project=scope[1:-1] if scope else 'main'
                    module_preview = self.path == '/api/preview' and body["path"].lower().endswith(".bsl")
                    external_main_dcs = self.path == '/api/create' and body.get('externalMainDcs') is True
                    if module_preview or external_main_dcs or self.path == '/api/remove-object' or (not dump.external and self.path in (
                            '/api/save', '/api/create', '/api/support')):
                        locks.enter_context(project_lock(dump.root))
                    if (self.path != '/api/preview' or module_preview) and workspace.busy(project):
                        raise Conflict(tr('Платформа читает файлы этого проекта. Повторите сохранение после завершения обновления.'))
                    if self.path in ('/api/create', '/api/remove-object') or (
                            self.path == '/api/save' and body["path"].endswith(".xml")):
                        workspace.check_kind(project)
                    if self.path == '/api/convert-xml':
                        if scope or dump.external or body['path'] != 'Configuration.xml' or not any(
                                p["id"] == "main" and p["kind"] == "configuration" for p in workspace.state["projects"]):
                            raise ValueError(tr("Выберите основную конфигурацию"))
                        payload = xml_conversion.convert(dump.root, body["targetVersion"], revision=body.get("revision"))
                    elif self.path == '/api/validate':
                        if scope or dump.external or workspace.busy() or not any(
                                p["id"]=="main" and p["kind"]=="configuration" for p in workspace.state["projects"]):
                            raise ValueError(tr("Выберите свободную основную конфигурацию"))
                        payload = self.server.validations.run(workspace, dump, body)
                    elif self.path == '/api/remove-object':
                        workspace.check_removal(dump, body["path"])
                        with workspace.guard if dump.external else nullcontext():
                            payload = object_removal.archive(dump, body, commit, Conflict, lambda: workspace.release_indexer(dump))
                            if dump.external:
                                build = workspace.build_external(project)
                                if build:
                                    payload["build"] = build
                    elif self.path == '/api/create':
                        with workspace.guard if dump.external else nullcontext():
                            payload = creation.create(dump, body, Conflict, lambda: workspace.release_indexer(dump),
                                                      external_main_dcs=external_main_dcs)
                            if dump.external:
                                build = workspace.build_external(project)
                                if build:
                                    payload['build'] = build
                    elif self.path == '/api/support':
                        # 路径仅用于定位项目，不能作为规则字段传给严格校验器。
                        if dump.external or body.pop('path') != 'Configuration.xml':
                            raise ValueError(tr('Для изменения поддержки выберите конфигурацию'))
                        folder=None
                        if body.get('action')=='enableEditing':
                            if workspace.busy():
                                raise Conflict(tr('Дождитесь завершения команды платформы 1С.'))
                            folder=workspace.platform.version_folder('')
                        payload=save_support(dump,body,folder)
                    elif dump.external and self.path == '/api/save':
                        # 提交和登记新版本共用发布锁，防止旧构建在两步之间覆盖输出。
                        with workspace.guard:
                            payload = save(dump, body)
                            if payload['revision'] != body['revision']:
                                build = workspace.build_external(project)
                                if build:
                                    payload['build'] = build
                                    payload['externalBuild'] = workspace.external_build_status(project)
                    else:
                        payload=save(dump,body,self.path=='/api/preview')
                    if self.path == '/api/save' and 'X-Better-Tools-Workspace' in self.headers:
                        if address.lower().endswith(".bsl") and payload["revision"] != body["revision"]:
                            self.server.modules.changed(address, payload["revision"])
                        elif "bindCommand" in body:
                            current = payload["bindingInfo"]["moduleRevision"]
                            if current != body["bindCommand"]["moduleRevision"]:
                                self.server.modules.changed(address[:-4] + "/Module.bsl", current)
                    qualify(payload,scope)
                workspace.events.completed(self.path, body, payload)
            self.reply(payload)
        except Conflict as exc:
            self.failure(exc, 409)
        except (OSError,ValueError,IndexError,TypeError,KeyError,AttributeError,ET.ParseError) as exc:
            self.failure(exc)
        except Exception as exc:
            self.failure(exc, 500, tr('Внутренняя ошибка сервера IDE'))

    def preferred_language(self):
        return os.environ.get("ONEC_SYSTEM_LANGUAGE") or self.headers.get("Accept-Language", "")

    @request_language
    def do_GET(self):
        if not self.local():
            self.send_error(403)
            return
        url=urlsplit(self.path)
        path=unquote(url.path)
        try:
            if path == '/tree_search.wasm':
                if os.getenv("BT_DISABLE_RUST") == "1" or not SEARCH_WASM.is_file():
                    self.reply(b"", 204, "application/wasm")
                else:
                    self.reply(SEARCH_WASM.read_bytes(), 200, "application/wasm")
                return
            if path.startswith('/api/'):
                if path == '/api/module-events':
                    self.start_stream("text/event-stream")
                    address = workspace_mcp.server_url(self.server.server_port) if self.server.mcp_enabled else ""
                    self.wfile.write(f"event: mcp\ndata: {address}\n\n".encode())
                    if address:
                        self.server.modules.listen(self.connection)
                    return
                if path == '/api/source-changes':
                    guard = self.server.workspace.sources
                    params = parse_qs(url.query)
                    after = int(params.get('after', ['0'])[0])
                    token = params.get('token', [''])[0]
                    changes = guard.changes(after, token) if guard else dict(
                        polling=True, revision=0, token='', paths=[], roots=[])
                    bases = self.server.workspace.base_status
                    if 'git' in params:
                        changes = dict(changes, git=git_workspace.tree_stamps(self.server.workspace))
                    if 'history' in params:
                        changes = dict(changes, history=git_history.stamp(self.server.workspace, params['history'][0]))
                    seen = params.get('points', [''])[0]
                    if seen.isdecimal():
                        changes = dict(changes, points=breakpoints.news(self.server.workspace, int(seen)))
                    self.reply(dict(changes, workspaceRevision=self.server.workspace.state["revision"],
                                    platformRunning=self.server.workspace.busy(),
                                    baseStatus=bases.revision if bases else 0))
                    return
                if path == '/api/base-status':
                    bases = self.server.workspace.base_status
                    self.reply(bases.view() if bases else dict(revision=0, bases=[]))
                    return
                if path == '/api/base-status/diff':
                    bases = self.server.workspace.base_status
                    params = {key: values[0] for key, values in parse_qs(url.query).items()}
                    self.reply(bases.difference(params.get('id'), params.get('group'), params.get('version'),
                                                params.get('file')) if bases else dict(outdated=True))
                    return
                if path == '/api/base-status/changes':
                    bases = self.server.workspace.base_status
                    params = {key: values[0] for key, values in parse_qs(url.query).items()}
                    self.reply(bases.changes(
                        params.get('id'), params.get('group'), params.get('version'), params.get('kind', ''),
                        params.get('object', ''), int(params.get('offset', 0)), int(params.get('limit', PAGE)),
                    ) if bases else dict(outdated=True))
                    return
                if path == '/api/events/output':
                    event_id = int(parse_qs(url.query).get('id', ['0'])[0])
                    self.reply(dict(outputPath=self.server.workspace.events.build_output(event_id)))
                    return
                if path == '/api/events':
                    after = int(parse_qs(url.query).get('after', ['0'])[0])
                    self.reply(self.server.workspace.events.read(after))
                    return
                rel = parse_qs(url.query).get('path',[''])[0]
                if path == "/api/template-file":
                    with self.server.writer:
                        dump, rel, _ = self.server.workspace.resolve(rel)
                        resource = templates.resource(dump, rel)
                        if not resource or resource.kind not in templates.FILES or resource.raw is None:
                            raise ValueError(tr("Нет файла макета"))
                        if resource.revision(resource.raw) != parse_qs(url.query).get("revision", [""])[0]:
                            raise Conflict(tr("Макет изменён на диске. Откройте его заново."))
                    self.reply(resource.raw, 200, "application/octet-stream")
                    return
                if path == "/api/thumbnail":
                    with self.server.writer:
                        dump, rel, _ = self.server.workspace.resolve(rel)
                        if dump.external or not pictures.matches(rel):
                            raise ValueError(tr("Миниатюра есть только у общих картинок"))
                        # The stamp is taken first: a later change is then noticed by the client.
                        stamp = metadata_stamp(dump, rel)
                        image = pictures.thumbnail(dump, rel) if stamp else None
                    content, mime = image or (b"", "application/octet-stream")
                    # An SVG from the sources is untrusted, even when opened directly.
                    headers = [("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; sandbox")]
                    if stamp:
                        headers.append(("ETag", f'"{stamp}"'))
                    # 204 keeps the generic icon without an error in the browser console.
                    self.reply(content, 200 if image else 204, mime, headers)
                    return
                # Windows 读取描述文件时禁止替换。读写同一份元数据须在同一个锁内完成。
                if path == '/api/relations/Role':
                    with self.server.writer:
                        dump, rel, scope = self.server.workspace.resolve(rel or 'Configuration.xml')
                    payload = qualify(dump.relations(rel, 'Role', self.server.writer), scope)
                elif path in ('/api/subsystem-synonyms', '/api/picture-synonyms'):
                    with self.server.writer:
                        dump, _, _ = self.server.workspace.resolve(rel or 'Configuration.xml')
                    payload = (dump.subsystem_synonyms(self.server.writer, ('CommonPicture',))
                               if path == '/api/picture-synonyms' else dump.subsystem_synonyms(self.server.writer))
                elif path in ('/api/workspace','/api/progress','/api/external-build','/api/compare-progress','/api/modules'):
                    payload = self.api(path,rel)
                else:
                    with self.server.writer:
                        payload = self.api(path,rel)
                if path == "/api/module" and parse_qs(url.query).get("tabs") == ["1"]:
                    # Compare the complete text with Monaco's LF model. Never wait for windows under the writer lock.
                    text = payload["text"].replace("\r\n", "\n").replace("\r", "\n")
                    payload["textSha256"] = revision(text.encode())
                    payload["tabs"] = self.server.modules.states(rel, payload["textSha256"])
                self.reply(payload)
            else:
                file=(WEB/(path[1:] or 'index.html')).resolve()
                if not file.is_relative_to(WEB) or not file.is_file():
                    self.send_error(404)
                    return
                content = file.read_bytes()
                if file == WEB/'index.html':
                    content = ide_settings.page(self.server.workspace, content, self.preferred_language())
                self.reply_file(file, content)
        except FileNotFoundError as exc:
            if path in ("/api/document", "/api/module"):
                self.failure(exc, 404, tr("Файл не найден."))
            else:
                self.failure(exc, 404 if path in ("/api/branch", "/api/text") else 400)
        except (OSError,ValueError,IndexError,AttributeError,ET.ParseError) as exc:
            self.failure(exc)
        except Exception as exc:
            self.failure(exc, 500, tr('Внутренняя ошибка сервера IDE'))

    def reply(self,payload,status=200,mime='application/json; charset=utf-8',headers=()):
        # При сверке после сохранения оба ответа должны одинаково представлять варианты TypeLink.
        if (isinstance(payload, dict) and "formPreview" in payload and "nodes" in payload
                and self.headers.get("X-Better-Tools-Form") in ("compact-v1", "open-v1", "properties-v1")):
            import form_preview
            form_preview.compact(payload)
        data=payload if isinstance(payload,bytes) else json.dumps(payload,ensure_ascii=False).encode()
        try:
            self.send_response(status)
            self.send_header('Content-Type',mime)
            self.send_header('Cache-Control','max-age=86400' if self.path.startswith('/vendor/') else 'no-store')
            self.send_header('Content-Length',str(len(data)))
            self.send_header('X-Content-Type-Options','nosniff')
            self.send_header('Cross-Origin-Resource-Policy','same-origin')
            self.send_header('X-Frame-Options','DENY')
            for name, value in headers:
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(data)
        except (ConnectionResetError,BrokenPipeError,ConnectionAbortedError):
            self.close_connection = True


class WorkspaceServer(ThreadingHTTPServer):
    mcp_enabled = False
    stop_requested = False
    # Windows 的 SO_REUSEADDR 允许第二个进程抢占正在监听的端口。
    allow_reuse_address = os.name != "nt"
    # Страница открывает много коротких соединений. При полной очереди Windows сразу отказывает браузеру.
    request_queue_size = 128

    def request_stop(self, _signal, _frame):
        # A signal can interrupt a lock holder. Shut down from the server loop.
        self.stop_requested = True

    def service_actions(self):
        if self.stop_requested:
            raise SystemExit(0)

    def server_bind(self):
        self.proxy = mcp_proxy.Proxy()
        self.validations = configuration_validation.Validations()
        self.modules = workspace_mcp.ModuleWindows()
        # HTTPServer спрашивает у DNS имя адреса 127.0.0.1. Без ответа (macOS, VPN, нет сети) запуск ждёт десятки секунд.
        TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]


def stop_processes(workspace):
    """The debugger goes first: a stopped 1C can continue only while its debug server is alive."""
    try:
        if workspace.platform.debug_session:
            workspace.platform.debug_session.close()
    finally:
        try:
            # Give an established agent time to flush its cache. Do not wait
            # behind a pending login that needs stop_batches to interrupt it.
            workspace.main_connection.close(blocking=False)
        finally:
            reader_processes.stop_batches()


def notify_debug_window(*, error_view=False):
    # A line with no data from the debugger. The IDE reads state through its normal workspace API.
    try:
        print("debug error" if error_view else "debug stopped", flush=True)
    except OSError:
        pass  # The native window has already closed its pipe.


def run(root,port=None,stdio_parent=False,electron_bsl=False,native=False):
    if sys.platform == "darwin":
        root = workspace_path(Path(root).resolve(strict=True))
    dump=Dump(root)
    enabled = True
    desktop = native or electron_bsl
    managed = port is None or desktop
    if managed:
        options = workspace_mcp.settings(dump.root)
        enabled = options["enabled"]
        if not enabled and not desktop:
            raise ValueError(tr("MCP отключён в настройках рабочей области."))
        port = options["port"] if enabled else 0
    try:
        server = WorkspaceServer(('127.0.0.1',port),Handler)
    except OSError as exc:
        raise ValueError(tr("Порт MCP {port} занят или недоступен. Проверьте настройки рабочей области (F2).", {'port': format(port)})) from exc
    lock = workspace_mcp.reader_lock(dump.root, desktop=desktop) if managed else nullcontext()
    with server, lock, ExitStack() as lifetime:
        server.workspace_key = root_key(dump.root)
        server.mcp_enabled = enabled
        host = ElectronHost() if electron_bsl else None
        server.workspace=Workspace(dump, analyzer_host=host)
        server.writer=server.workspace.writer
        server.workspace.notify_import = server.modules.workspace
        if (sys.platform.startswith("linux") and not electron_bsl
                and threading.current_thread() is threading.main_thread()):
            previous = signal.signal(signal.SIGTERM, server.request_stop)
            lifetime.callback(signal.signal, signal.SIGTERM, previous)
        try:
            with using(ide_settings.request_language(server.workspace, os.environ.get("ONEC_SYSTEM_LANGUAGE", "ru"))):
                server.workspace.start_guard()
                server.workspace.start_main_connection()
                server.workspace.snapshots.start()
            if stdio_parent or host:
                # py.exe 是启动器。父进程关闭管道后由实际运行的 Python 结束服务。
                def watch_parent():
                    try:
                        if host:
                            host.serve()
                        else:
                            # SIGTERM can finish the reader while this wait is still blocked.
                            os.read(sys.stdin.fileno(), 1)
                    finally:
                        server.shutdown()
                threading.Thread(target=watch_parent, daemon=True).start()
            print(workspace_mcp.server_url(server.server_port) + "/", flush=True)
            if native:
                server.workspace.platform.on_debug_stop = notify_debug_window
            server.serve_forever()
        finally:
            try:
                stop_processes(server.workspace)
            finally:
                try:
                    server.proxy.close()
                finally:
                    server.workspace.close()


if __name__=='__main__':
    reader_processes.bind_reader_lifetime()
    parser=argparse.ArgumentParser()
    parser.add_argument('root',type=Path)
    parser.add_argument('--port',type=int)
    parser.add_argument('--stdio-parent',action='store_true')
    parser.add_argument('--electron-bsl',action='store_true')
    parser.add_argument('--native',action='store_true')
    a=parser.parse_args()
    try:
        run(a.root,a.port,a.stdio_parent,a.electron_bsl,a.native)
    except ValueError as exc:
        if a.electron_bsl or a.native:
            print(f"error: {exc}", flush=True)
        parser.error(str(exc))
