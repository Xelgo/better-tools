"""Read a hierarchical Designer XML export. No writes into the configuration."""
from language import error_text, render, tr
from pathlib import Path
import xml.etree.ElementTree as ET
from xml.parsers import expat
from collections import defaultdict
from contextlib import nullcontext
from copy import deepcopy
from functools import lru_cache
import re
import csv
import hashlib
import os
import threading
import base64
import zipfile
import zlib
import templates
import form_bases
from storage import is_service_path
from form_resources import picture_folder, picture_path, safe_file
from object_kinds import GENERAL, LABELS, creatable_kinds, object_path, plural, tree_order
from data_types import ENUM_NAMES, FORM_NAMES, attribute_source


NAME = re.compile(r"(?:[^\W\d]|_)[\w]{0,79}")


def validate_name(value):
    if isinstance(value, str) and len(value) > 80:
        raise ValueError(tr("Имя должно начинаться с буквы или _ и содержать до 80 букв, цифр или _"))
    return existing_name(value)


def existing_name(value):
    """An identifier already in an export may exceed the wizard's 80 characters."""
    if not isinstance(value, str) or not re.fullmatch(r"[^\W\d]\w*", value):
        raise ValueError(tr("Имя должно начинаться с буквы или _ и состоять из букв, цифр и _."))
    if re.fullmatch(r"CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9]", value, re.IGNORECASE):
        raise ValueError(tr("Имя зарезервировано системой"))
    return value


_GUID = rb'[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}'
_RULE = re.compile(rb'([012]),(-1|[012]),(' + _GUID + rb'),(' + _GUID + rb'),')
_TEXT = rb'"(?:[^"]|"")*"'
# 设计器取消支持后仍保留完整的零供应商记录。不能只看数量，否则截断的文件也会解锁。
_EMPTY_PARENT = b'{6,0,0,0,1,0}'
NO_DELIVERIES = (_EMPTY_PARENT, b'\xef\xbb\xbf' + _EMPTY_PARENT)
_MULTIPLE = re.compile(rb'(?:\xef\xbb\xbf)?\{6,[01],(?:[2-9]|[1-9]\d+),')
_HEADER = re.compile(rb'(?:\xef\xbb\xbf)?\{6,([01]),1,(' + _GUID + rb'),([01]),(' + _GUID
                     + rb'),(' + _TEXT + rb',' + _TEXT + rb',' + _TEXT + rb'),(\d+),')
_TOKEN = re.compile(rb'(' + _TEXT + rb'|[^,{}"]+)(,|\})')


def _support_tail(raw, offset):
    """Read variable-length v6 sections before the ten default user rules."""
    def take(pattern, last=False):
        nonlocal offset
        token = _TOKEN.match(raw, offset)
        if (not token or token[2] != (b'}' if last else b',')
                or not re.fullmatch(pattern, token[1])):
            raise ValueError(tr.shared('Повреждены параметры поддержки формата 6'))
        offset = token.end()
        return token[1]

    take(rb'[01]')  # Key
    for _ in range(int(take(rb'\d+'))):
        take(_TEXT)
    for _ in range(int(take(rb'\d+'))):
        take(_GUID)
        take(rb'-1|[012]')
    update_available = take(rb'[01]') == b'1'
    for _ in range(int(take(rb'\d+'))):
        take(_GUID)
        take(rb'[01]')
    take(rb'-?\d+')
    warning_mode = int(take(rb'[012]'))
    for index in range(4):
        take(rb'[01]')
        take(rb'-?\d+', last=index == 3)
    if raw[offset:].strip():
        raise ValueError(tr.shared('Неизвестные данные после параметров поддержки'))
    return update_available, warning_mode


class Support:
    """One Designer v6 parent. Rule edits and enabling changes are separate operations."""
    def __init__(self, raw=None):
        self.raw = raw
        self.revision = hashlib.sha256(raw or b'').hexdigest()
        self.rules = {}
        self.parent_ids = {}
        self.names = {}
        self.file_state = self.store_mode = ''
        self.parent_id = self.version_id = ''
        self.new_warning_mode = None
        self.update_available = False
        self._error = ''
        self.version = self.vendor = self.name = ''
        if raw is None or raw in NO_DELIVERIES:
            return
        header = _HEADER.match(raw)
        if not header:
            if _MULTIPLE.match(raw):
                raise ValueError(tr.shared('В конфигурации несколько поставок. IDE поддерживает только одну.'))
            raise ValueError(tr.shared('Ожидается одна поставка формата 6.'))
        # File state and storage mode are independent. Changing the mode cannot create the supplier CF.
        self.file_state = 'Normal' if header[1] == b'0' else 'Distributive'
        self.parent_id = header[2].decode().lower()
        self.store_mode = 'File' if header[3] == b'0' else 'Self'
        self.version_id = header[4].decode().lower()
        self.version, self.vendor, self.name = next(csv.reader([header[5].decode('utf-8')]))
        offset = header.end()
        for _ in range(int(header[6])):
            item = _RULE.match(raw, offset)
            if not item:
                raise ValueError(tr.shared('Не удалось прочитать правила поддержки'))
            uid = item[3].decode().lower()
            if uid in self.rules:
                raise ValueError(tr.shared('Повторяющийся объект поставки'))
            if item[3].lower() != item[4].lower():
                self.parent_ids[uid] = item[4].decode().lower()
            self.rules[uid] = (int(item[1]), int(item[2]), offset)
            offset = item.end()
        if not self.rules:
            raise ValueError(tr.shared('В поставке отсутствуют правила объектов'))
        self.update_available, self.new_warning_mode = _support_tail(raw, offset)

    @property
    def error(self):
        return render(self._error)

    @error.setter
    def error(self, value):
        self._error = value

    @error.deleter
    def error(self):
        del self._error

    @property
    def locked(self):
        # A configuration-wide lock takes precedence over individual object rules.
        return self.file_state == 'Distributive' and self.new_warning_mode == 0

    def mode(self, uid):
        if self.locked or self.error:
            return 0
        mode, delivery, _ = self.rules.get(uid, (2, 0, None))
        return 0 if delivery == 2 else mode

    def enable_editing(self, root_id, objects=0):
        """Open the root. The other objects get one rule: 0 keeps them locked, 1 edits them with support."""
        if not self.locked or self.error or not self.name.isidentifier():
            raise ValueError(tr('Включить изменения можно только для закрытой поставки формата 6'))
        if root_id not in self.rules:
            raise ValueError(tr('В правилах поставки нет UUID конфигурации'))
        if self.rules[root_id][1] == 2:
            raise ValueError(tr('Поставщик запретил изменение корня конфигурации'))
        if type(objects) is not int or objects not in (0, 1):
            raise ValueError(tr('Недопустимое правило для объектов поставки'))
        header = _HEADER.match(self.raw)
        result = bytearray(self.raw)
        # 仅切换到 Normal/File 会让被全局锁遮蔽的可编辑规则全部生效。按本地 UUID 解锁配置根，其余对象用用户选择的规则。
        for field in (1, 3):
            result[header.start(field)] = ord('0')
        for uid, (_, delivery, pos) in self.rules.items():
            result[pos] = ord('1') if uid == root_id or (objects and delivery != 2) else ord('0')
        return bytes(result)

    def rewrite(self, changes):
        if self.error or self.locked or not self.rules or not isinstance(changes,dict):
            raise ValueError(tr('Невозможно записать правила поддержки в этом режиме'))
        result = bytearray(self.raw)
        for uid, mode in changes.items():
            if uid not in self.rules or type(mode) is not int or mode not in (0,1,2):
                raise ValueError(tr('Недопустимый объект или правило поддержки'))
            _, delivery, pos = self.rules[uid]
            if delivery == 2 and mode != 0:
                raise ValueError(tr('Поставщик запретил изменение объекта'))
            result[pos] = 48 + mode
        return bytes(result)

    def summary(self):
        return dict(revision=self.revision, locked=self.locked, error=self.error,
                    fileState=self.file_state, storeMode=self.store_mode, parentId=self.parent_id,
                    versionId=self.version_id, newWarningMode=self.new_warning_mode,
                    updateAvailable=self.update_available, vendor=self.vendor, name=self.name,
                    version=self.version, present=bool(self.rules))

    def index(self, file):
        # ConfigDumpInfo is optional and is only a navigation index, never write authority.
        try:
            with file.open('rb') as stream:
                for _, el in ET.iterparse(stream):
                    uid = el.get('id','').lower()
                    name = el.get('name','')
                    if len(uid)==36 and name and el.tag.rpartition('}')[2]=='Metadata':
                        self.names[name] = uid
                    el.clear()
        except (OSError, ET.ParseError):
            self.names.clear()

    def describe(self, fallback=None):
        names = {uid:name for name,uid in (self.names or fallback or {}).items()}
        rows = [[uid,names.get(uid,''),mode,delivery,self.parent_ids.get(uid)]
                for uid,(mode,delivery,_) in self.rules.items()]
        rows.extend([uid,name,2,None] for uid,name in names.items() if uid not in self.rules)
        return dict(**self.summary(), rows=rows, labels=dict({k: tr(v) for k, v in LABELS.items()}, Configuration=tr('Конфигурация')))

    def locked_folders(self, root):
        # 跳过锁定对象自身的 Ext，不能跳过 Forms 等有独立支持规则的子目录。
        result=set()
        for name,uid in self.names.items():
            if self.mode(uid):
                continue
            parts=name.split('.')
            if len(parts)==2 and parts[0]=='Configuration':
                result.add(str(root/'Ext'))
            elif len(parts)==2 or (len(parts)==4 and parts[2] in ('Command','Form')):
                base=root
                for k in range(0,len(parts),2):
                    base=base/plural(parts[k])/parts[k+1]
                result.add(str(base/'Ext'))
        return result

    def annotate(self, nodes, mode):
        modes = {}
        for n in nodes:
            parent = modes.get(n['parent'], mode)
            uid = next((p['value'].lower() for p in n['props'] if p['key']=='UUID'), '')
            own = self.mode(uid) if uid and uid in self.rules else parent
            modes[n['id']] = n['support'] = own if parent else 0
            if uid:
                n['supportId'] = uid

# 配置树还包含语言、子系统等不可加入组成的节点，选择器与保存校验共用此顺序。
SUBSYSTEM_KINDS = """CommonModule SessionParameter Role CommonAttribute ExchangePlan
FilterCriterion EventSubscription ScheduledJob Bot FunctionalOption FunctionalOptionsParameter
DefinedType SettingsStorage CommonCommand CommandGroup CommonForm CommonTemplate CommonPicture
XDTOPackage WebService HTTPService WSReference IntegrationService StyleItem Style
Constant Catalog Document DocumentJournal Enum Report DataProcessor ChartOfCharacteristicTypes
ChartOfAccounts ChartOfCalculationTypes InformationRegister AccumulationRegister AccountingRegister
CalculationRegister BusinessProcess Task""".split()
MODULES = dict(ObjectModule='Модуль объекта', ManagerModule='Модуль менеджера',
    Module='Модуль', RecordSetModule='Модуль набора записей', ValueManagerModule='Модуль менеджера значения',
    CommandModule='Модуль команды', SessionModule='Модуль сеанса',
    ManagedApplicationModule='Модуль управляемого приложения',
    OrdinaryApplicationModule='Модуль обычного приложения', ExternalConnectionModule='Модуль внешнего соединения')

PREDEFINED = {
    'Catalog': 'CatalogPredefinedItems',
    'ChartOfCharacteristicTypes': 'PlanOfCharacteristicKindPredefinedItems',
    'ChartOfAccounts': 'ChartOfAccountsPredefinedItems',
    'ChartOfCalculationTypes': 'CalculationTypePredefinedItems',
}
EXTRAS = dict(Template='Содержимое макета', Predefined='Предопределённые данные',
    CommandInterface='Командный интерфейс', Rights='Права', Schedule='Расписание',
    Content='Состав', Flowchart='Карта маршрута', WSDefinition='Описание веб-сервиса',
    Package='Пакет XDTO', Help='Справка', Picture='Описание картинки')

# The order in the XML is for serialization. Keep the order of objects within a
# section, but put the sections in the order familiar to 1C developers.
SECTION_ORDER = {kind:i for i,kind in enumerate((
    'Recalculation','Dimension','Resource','AddressingAttribute','Attribute',
    'AccountingFlag','ExtDimensionAccountingFlag','TabularSection','EnumValue',
    'Column','Operation','URLTemplate','IntegrationServiceChannel','Table','Cube',
    'Function','Form','Command','Template'))}

TYPE_NAMES = dict(string='Строка', decimal='Число', boolean='Булево', dateTime='Дата',
    DocumentObject='ДокументОбъект', CatalogObject='СправочникОбъект', FormattedString='ФорматированнаяСтрока',
    ValueListType='СписокЗначений', ValueTable='ТаблицаЗначений', ValueTree='ДеревоЗначений',
    DynamicList='ДинамическийСписок', DataProcessorObject='ОбработкаОбъект', ReportObject='ОтчетОбъект',
    ExternalDataProcessorObject='ВнешняяОбработкаОбъект', ExternalReportObject='ВнешнийОтчетОбъект',
    Date='Дата', Time='Время', DateTime='Дата и время', CatalogRef='СправочникСсылка',
    DocumentRef='ДокументСсылка', EnumRef='ПеречислениеСсылка', DefinedType='ОпределяемыйТип',
    ChartOfAccountsRef='ПланСчетовСсылка', ChartOfCalculationTypesRef='ПланВидовРасчётаСсылка',
    ChartOfCharacteristicTypesRef='ПланВидовХарактеристикСсылка', BusinessProcessRef='БизнесПроцессСсылка',
    TaskRef='ЗадачаСсылка', ExchangePlanRef='ПланОбменаСсылка', UUID='УникальныйИдентификатор',
    ValueStorage='ХранилищеЗначения', AnyIBRef='ЛюбаяСсылка', Characteristic='Характеристика',
    BusinessProcessRoutePointRef='ТочкаМаршрутаБизнесПроцессаСсылка')
TYPE_NAMES.update(FORM_NAMES)
TYPE_NAMES.update(ENUM_NAMES)
TYPE_NAMES.update(
    ChartOfCharacteristicTypesObject="ПланВидовХарактеристикОбъект", ChartOfAccountsObject="ПланСчетовОбъект",
    ChartOfCalculationTypesObject="ПланВидовРасчетаОбъект", BusinessProcessObject="БизнесПроцессОбъект",
    TaskObject="ЗадачаОбъект", ExchangePlanObject="ПланОбменаОбъект",
    InformationRegisterRecordSet="РегистрСведенийНаборЗаписей",
    InformationRegisterRecordManager="РегистрСведенийМенеджерЗаписи",
    AccumulationRegisterRecordSet="РегистрНакопленияНаборЗаписей",
    AccountingRegisterRecordSet="РегистрБухгалтерииНаборЗаписей",
    CalculationRegisterRecordSet="РегистрРасчетаНаборЗаписей")

def type_summary(props):
    types=props.find('Type')
    if types is None:
        return ''
    return ', '.join(filter(None, (_type_labels(part) for part in
        [types, *types.findall('CheckValue'), *types.findall('ExtendValue'), *types.findall('NotifyValue')])))


def _type_labels(types):
    labels=[]
    for item in types:
        if item.tag not in ('Type','TypeSet','TypeId') or not item.text:
            continue
        kind,point,suffix=item.text.strip().split(':')[-1].partition('.')
        label=TYPE_NAMES.get(kind,kind)+point+suffix
        if kind=='string':
            length=types.findtext('StringQualifiers/Length')
            if length:
                label+=f" ({'неограниченная' if length=='0' else length})"
        elif kind=='decimal':
            digits=types.findtext('NumberQualifiers/Digits')
            fraction=types.findtext('NumberQualifiers/FractionDigits','0')
            if digits:
                label+=f' ({digits}, {fraction})'
        elif kind=='dateTime':
            label=TYPE_NAMES.get(types.findtext('DateQualifiers/DateFractions'),label)
        labels.append(label)
    return ', '.join(labels)

def indexed(parent, ref, *tags):
    """Index among all siblings, as in the property palette's XML references."""
    for i,child in enumerate(parent):
        child_ref=f'{ref}.{i}'
        if not tags:
            yield child,child_ref
        elif child.tag==tags[0]:
            yield from indexed(child,child_ref,*tags[1:])

def xml(source):
    root=ET.fromstring(source) if isinstance(source,bytes) else ET.parse(source).getroot()
    for el in root.iter():
        el.tag=el.tag.rpartition('}')[2]
    return root


def role_xml(raw, path, needle, key):
    try:
        header = raw[:256].lower()
        utf8 = b"\0" not in header and (b"encoding" not in header or b"utf-8" in header)
        if utf8 and needle not in raw and b"&#" not in raw and re.search(rb"<Rights[\s/>]", raw):
            names = re.findall(rb'<(?:\w+:)?name\b[^>]*>([^<.]+\.[^<]+)', raw)
            if not any(value.decode().strip().casefold() == key for value in names):
                # Проверить целостность XML без построения дерева прав.
                expat.ParserCreate(namespace_separator="}").Parse(raw, True)
                return None
        root = xml(raw)
    except (ET.ParseError, expat.ExpatError, ValueError, LookupError) as exc:
        raise ValueError(tr("Не удалось прочитать права в {path}", {"path": path})) from exc
    if root.tag != "Rights":
        raise ValueError(tr("В файле {path} нет корневого элемента Rights", {"path": path}))
    return root

EXTERNAL_FORMATS = {"ExternalDataProcessor": ".epf", "ExternalReport": ".erf"}


def external_object(file):
    root = xml(file)
    if (root.tag != "MetaDataObject" or len(root) != 1 or root[0].tag not in EXTERNAL_FORMATS
            or not root[0].findtext("Properties/Name")):
        raise ValueError(tr("В XML нет внешней обработки или отчёта"))
    return root[0]


def localized(el, field, language='ru'):
    items=el.findall(field+'/item')
    best=next((i for i in items if i.findtext('lang')==language),items[0] if items else None)
    return best.findtext('content','') if best is not None else el.findtext(field,'') or ''

def node(label, kind, **keys):
    return dict(label=label,kind=kind,**keys)

def group(t,children):
    return node(tr(LABELS[t]) if t in LABELS else t,'group',type=t,children=children)

PICTURE_TYPES = {"png": "png", "jpg": "jpeg", "gif": "gif", "bmp": "bmp", "ico": "x-icon", "svg": "svg+xml"}
TITLE_IMAGE = re.compile(r'<img\s+(0:[\da-f]{8}(?:-[\da-f]{4}){3}-[\da-f]{12})\s*/>', re.I | re.ASCII)


class PreviewConfiguration:
    """Сведения для форм без хранения всего дерева Configuration.xml."""

    def __init__(self, root):
        self.properties = root.find("Configuration/Properties")
        self.objects = tuple((item.tag, item.text.strip()) for item in
                             root.iterfind("Configuration/ChildObjects/*") if item.text)
        self.languages = tuple(item.text for item in root.iterfind("Configuration/ChildObjects/Language")
                               if item.text and item.text.isidentifier())
        self.roles = tuple(item.text for item in root.iterfind("Configuration/ChildObjects/Role")
                           if item.text and item.text.isidentifier())


class Dump:
    def __init__(self, root, external=None):
        self.root=Path(root).resolve(strict=True)
        self.external=external
        self.source_root=self.root/Path(external).stem if external else self.root
        if external:
            self._support=Support()
        self.support_path=self.root/'Ext'/'ParentConfigurations.bin'
        self._support_lock=threading.Lock()
        self._stamp=None
        self._preview_owners = None, None, ()
        self._preview_lock = threading.Lock()
        self._preview_xml = lru_cache(maxsize=32)(lambda path, stamp: xml(path))
        self._preview_commands = {}
        self._preview_picture_ids = {}
        self.form_bases = form_bases.Index()
        self._movements = {}
        self._preview_config = None, None
        self._preview_config_lock = threading.Lock()

    @property
    def support(self):
        if self.external:
            return self._support
        file=self.support_path
        with self._support_lock:
            stamp=None
            try:
                try:
                    info=file.stat()
                    stamp=(info.st_mtime_ns,info.st_size,info.st_ino)
                except FileNotFoundError:
                    stamp=()
                if file.resolve()!=file or file.is_symlink():
                    raise ValueError(tr.shared('Недопустимая ссылка на файл поддержки'))
                index=self.root/'ConfigDumpInfo.xml'
                if stamp and index.is_file():
                    stat=index.stat()
                    stamp+=stat.st_mtime_ns,stat.st_size,stat.st_ino
                if stamp==self._stamp:
                    return self._support
                data=Support(file.read_bytes() if stamp else None)
                if data.rules and index.resolve()==index:
                    data.index(index)
                self._support,self._stamp=data,stamp
                return data
            except (OSError,ValueError,csv.Error) as exc:
                data=Support()
                data.error=tr.shared("Только чтение. {str}", {'str': error_text(exc)})
                self._support,self._stamp=data,stamp if isinstance(exc,(ValueError,csv.Error)) else None
                return data

    def support_details(self):
        data=self.support
        details=self._support_rows(data)
        if data.store_mode == 'File' and data.name.isidentifier():
            relative = f'Ext/ParentConfigurations/{data.name}.cf'
            file = self.root / relative
            details['sourcePath'] = relative
            try:
                details['sourceFound'] = file.resolve() == file and file.is_file() and file.stat().st_size > 0
            except (OSError, RuntimeError):
                details['sourceFound'] = False
        return details

    def _support_rows(self, data):
        if data.names or not data.rules:
            return data.describe()
        # Git exports may omit ConfigDumpInfo. Read descriptors only on explicit request.
        names={}
        def collect(obj, prefix, base):
            name=obj.findtext('Properties/Name','')
            if not name:
                return
            key=prefix+obj.tag+'.'+name
            if obj.get('uuid'):
                names[key]=obj.get('uuid').lower()
            for item in obj.findall('ChildObjects/*'):
                if item.get('uuid'):
                    collect(item,key+'.',base)
                elif item.text and item.text.strip():
                    try:
                        file=self.path(base+object_path(item.tag,item.text.strip()))
                        if file.is_file():
                            collect(xml(file)[0],'' if obj.tag=='Configuration' else key+'.',
                                    file.relative_to(self.root).with_suffix('').as_posix()+'/')
                    except (ValueError,OSError,IndexError,ET.ParseError):
                        continue
        collect(xml(self.path('Configuration.xml'))[0],'','')
        return data.describe(names)

    def owner_id(self, rel, raw=None):
        """An Ext file belongs to its nearest descriptor, including nested form modules."""
        parts=list(Path(rel).parts)
        ext=next((i for i in range(len(parts)-2,-1,-1) if parts[i].lower()=='ext'),None)
        command=None
        if ext is not None:
            parts=parts[:ext]
            if len(parts)>=4 and parts[-2].lower()=='commands':
                command=parts[-1]
                parts=parts[:-2]
            rel='/'.join(parts)+'.xml' if parts else 'Configuration.xml'
            raw=None
        try:
            file=self.path(rel)
            if command:
                obj=xml(file)[0]
                return next((c.get('uuid','').lower() for c in obj.findall('ChildObjects/Command')
                             if c.findtext('Properties/Name','').casefold()==command.casefold()),'')
            if raw is not None:
                return xml(raw)[0].get('uuid','').lower()
            with file.open('rb') as stream:
                for _,el in ET.iterparse(stream,events=('start',)):
                    if 'uuid' in el.attrib:
                        return el.get('uuid').lower()
        except (OSError,ET.ParseError,IndexError):
            pass
        return ''

    def permission(self, rel, raw=None, support=None):
        data=support or self.support
        if not data.rules:
            return data.mode(''),''
        uid=self.owner_id(rel,raw)
        return (data.mode(uid) if uid else 0),uid

    def mark_tree(self, nodes, data, parent=None, prefix=''):
        for n in nodes:
            if n['kind']=='group':
                self.mark_tree(n['children'],data,parent,prefix)
                continue
            name=(prefix+'.' if prefix else '')+n['kind']+'.'+n['label']
            if n['kind'] in ('bsl','xml','sheet','dcs','predefined','rights','exchange','xdto','html','plaintext','templateFile'):
                mode,uid=parent
            elif 'owner' in n:
                uid=n.pop('_uid','')
                mode=data.mode(uid) if parent[0] and uid in data.rules else parent[0]
            elif name in data.names:
                uid=data.names[name]
                mode=data.mode(uid)
            else:
                mode,uid=self.permission(n['path'],support=data)
            n.update(support=mode,supportId=uid)
            if n.get('children'):
                self.mark_tree(n['children'],data,(mode,uid),name)

    def path(self, rel):
        p=(self.root/rel).resolve()
        # 同一个目录可以有多个处理文件，只允许访问当前描述文件及同名子目录。
        if self.external and p != self.root/self.external and not p.is_relative_to(self.source_root):
            raise ValueError(tr('Файл не принадлежит внешней обработке или отчёту'))
        package = re.fullmatch(r'XDTOPackages/\w+/Ext/Package\.bin', str(rel)) and p == self.root / rel
        if not p.is_relative_to(self.root) or is_service_path(p.relative_to(self.root)) or ':' in str(rel) or (
                p.suffix.lower() not in ('.xml','.bsl') and not package
                and not (templates.RESOURCE.fullmatch(str(rel)) and p == self.root / rel)):
            raise ValueError(tr('Недопустимый путь к файлу'))
        return p

    def modules(self, base, kind=None):
        from module_slots import SLOTS
        ext=self.path(base+'/Ext/X.xml').parent
        result=[]
        paths = {f for f in ext.glob('*.bsl') if f.is_file()}
        if not self.external and kind not in ("Form","CommonForm"):
            paths.update(ext/(stem+".bsl") for stem in SLOTS.get(kind, ()))
        for f in sorted(paths,key=lambda f:(f.stem!='ObjectModule', f.name)):
            result.append(node(tr(MODULES[f.stem]) if f.stem in MODULES and f.stem != 'Module' else MODULES.get(f.stem,f.stem),'bsl',path=f.relative_to(self.root).as_posix()))
        return result

    def mark_adoption(self, entry):
        # 仅读扩展对象自身的属性头，不能把后代的 ObjectBelonging 当成父对象的标记。
        entry["extensionOrigin"] = "unknown"
        try:
            with self.path(entry["path"]).open("rb") as stream:
                depth = 0
                for event, item in ET.iterparse(stream, events=("start", "end")):
                    if event == "start":
                        depth += 1
                        if depth == 2 and item.tag.rpartition("}")[2] != entry["kind"]:
                            return
                        continue
                    if depth == 3 and item.tag.rpartition("}")[2] == "Properties":
                        if item.findtext("{*}Name") == entry["label"]:
                            if item.findtext("{*}ObjectBelonging") == "Adopted":
                                entry["extensionOrigin"] = "borrowed"
                            else:
                                del entry["extensionOrigin"]
                        return
                    depth -= 1
        except (OSError, ValueError, ET.ParseError, LookupError):
            # 部分导出仍然保留导航项，但不能推断其来源。
            return

    def tree(self):
        if self.external:
            obj=external_object(self.path(self.external))
            props=obj.find('Properties')
            name=props.findtext('Name')
            return dict(kind=obj.tag,name=name,title=localized(props,'Synonym') or name,count=1,
                        children=self.children(self.external),support=self.support.mode(''),
                        supportId='',delivery=self.support.summary())
        root=xml(self.path('Configuration.xml'))
        cfg=root.find('Configuration')
        if cfg is None: raise ValueError(tr('В Configuration.xml отсутствует Configuration'))
        props=cfg.find('Properties')
        groups=defaultdict(list, {kind: [] for kind in creatable_kinds(root.get('version'))})
        extension = props.find("ConfigurationExtensionPurpose") is not None
        for item in cfg.findall('ChildObjects/*'):
            name=(item.text or '').strip()
            if name:
                entry = node(name, item.tag, path=object_path(item.tag, name))
                if extension:
                    self.mark_adoption(entry)
                groups[item.tag].append(entry)
        count=sum(map(len,groups.values()))
        document_groups=[group(t,groups.pop(t)) for t in ('DocumentNumerator','Sequence') if t in groups]
        if document_groups:
            groups['Document']=document_groups+groups['Document']
        from module_slots import ROOT_MODULES

        common=self.modules('.')
        existing = {entry["path"] for entry in common}
        root_modules = [
            node(tr(MODULES[slot]), "bsl", path=path, exists=path in existing)
            for path, slot in ROOT_MODULES.items()
        ]
        sections=[]
        for t in sorted(groups, key=tree_order):
            (common if t in GENERAL else sections).append(group(t,groups[t]))
        data=self.support
        uid=cfg.get('uuid','').lower()
        mode=data.mode(uid)
        children=[node(tr('Общие'),'group',type='General',children=common),*sections]
        self.mark_tree(children,data,(mode,uid))
        return dict(name=props.findtext('Name'),title=localized(props,'Synonym') or props.findtext('Name'),
                    version=props.findtext('Version'),vendor=props.findtext('Vendor'),count=count,
                    children=children,rootModules=root_modules,support=mode,supportId=uid,delivery=data.summary())

    def subsystem_synonyms(self, writer, kinds=SUBSYSTEM_KINDS):
        """Read just the descriptor headers, yielding the workspace lock between files."""
        with writer:
            cfg = xml(self.path('Configuration.xml')).find('Configuration')
            objects = [(e.tag, e.text.strip()) for e in cfg.findall('ChildObjects/*')
                       if e.tag in kinds and e.text and e.text.strip()]
        result = {}
        for kind, name in objects:
            try:
                with writer, self.path(object_path(kind, name)).open('rb') as stream:
                    for _, el in ET.iterparse(stream):
                        el.tag = el.tag.rpartition('}')[2]
                        if el.tag == 'Synonym':
                            props = ET.Element('Properties')
                            props.append(el)
                            title = localized(props, 'Synonym')
                            if title and title != name:
                                result[f'{kind}.{name}'] = title
                            break
                        if el.tag in ('Comment', 'Properties', 'ChildObjects'):
                            break
            except (OSError, ValueError, ET.ParseError):
                # In a partial export the name from Configuration.xml is still searchable.
                continue
        return result

    def subsystems(self, describe=None):
        """Read only subsystem definitions; no scan of the object files."""
        if self.external:
            return []
        cfg=xml(self.path('Configuration.xml')).find('Configuration')
        if cfg is None:
            raise ValueError(tr('В Configuration.xml отсутствует Configuration'))
        objects={}
        for child in cfg.findall('ChildObjects/*'):
            name=(child.text or '').strip()
            if name:
                objects[f'{child.tag}.{name}']=object_path(child.tag,name)
        known={key.casefold():path for key,path in objects.items()}
        result=[]

        def collect(rel,name):
            try:
                file = self.path(rel)
                raw = file.read_bytes()
                definition = xml(raw).find('Subsystem')
            except FileNotFoundError:
                # Partial Designer exports may omit some referenced objects.
                return set()
            if definition is None:
                raise ValueError(tr("Нет описания подсистемы в {rel}", {'rel': format(rel)}))
            paths=set()
            for item in definition.findall('Properties/Content/Item'):
                # Nested references belong to their enclosing top-level object.
                key='.'.join((item.text or '').strip().split('.',2)[:2])
                path=known.get(key.casefold())
                if path:
                    paths.add(path)
            own=sorted(paths)
            for child in definition.findall('ChildObjects/Subsystem'):
                member=(child.text or '').strip()
                if member:
                    nested=rel[:-4]+'/'+object_path('Subsystem',member)
                    paths.update(collect(nested,f'{name}.{member}'))
            row = dict(name=name, paths=sorted(paths), ownPaths=own)
            result.append(describe(rel, raw, definition, row) if describe else row)
            return paths

        for key,rel in objects.items():
            if key.startswith('Subsystem.'):
                collect(rel,key.partition('.')[2])
        return sorted(result,key=lambda item:item['name'].casefold())

    def common_attributes(self, rel):
        owner = xml(self.path(rel))[0]
        name = owner.findtext("Properties/Name")
        if not name or owner.tag not in LABELS:
            raise ValueError(tr("Нет имени объекта"))
        key = f"{owner.tag}.{name}".casefold()
        cfg = xml(self.path("Configuration.xml"))
        rows = []
        for entry in cfg.findall("Configuration/ChildObjects/CommonAttribute"):
            label = (entry.text or "").strip()
            path = object_path("CommonAttribute", label)
            try:
                props = xml(self.path(path)).find("CommonAttribute/Properties")
                if props is None:
                    raise ValueError(tr("Нет свойств общего реквизита"))
            except (OSError, ET.ParseError, ValueError) as exc:
                rows.append(dict(name=label, error=tr("Нет файла") if isinstance(exc, FileNotFoundError)
                                 else tr("Ошибка чтения")))
                continue
            override = next((item for item in props.findall("Content/Item")
                             if item.findtext("Metadata", "").strip().casefold() == key), None)
            use, condition = "Auto", ""
            if override is not None:
                use = override.findtext("Use") or "Auto"
                condition = override.findtext("ConditionalSeparation", "").strip()
            rows.append(dict(name=label, path=path, use=use, condition=condition,
                             autoUse=props.findtext("AutoUse", ""),
                             synonym=localized(props, "Synonym"), dataType=type_summary(props)))
        return rows

    def _relation_members(self, kind, writer=nullcontext()):
        with writer:
            cfg = xml(self.path('Configuration.xml'))
        for member in cfg.findall('Configuration/ChildObjects/' + kind):
            label = (member.text or '').strip()
            yield label, object_path(kind, label)

    def _document_movements(self, damaged=None):
        """Yield registered documents with their saved registers, or None without a descriptor.

        Names of unreadable descriptors go to the list, without a list such a descriptor is an error.
        """
        seen = {}
        for label, path in self._relation_members('Document'):
            document_key = label.casefold()
            if document_key in seen:
                continue
            seen[document_key] = None
            try:
                file = self.path(path)
                stat = file.stat()
                stamp = (label, stat.st_mtime_ns, stat.st_size, stat.st_ino)
                # Large configurations have thousands of documents. Only changed descriptors are read again.
                known = self._movements.get(document_key)
                if not known or known[0] != stamp:
                    props = xml(file).find('Document/Properties')
                    if props is None or props.findtext('Name') != label:
                        raise ValueError(f'Неверное описание документа: {path}')
                    refs = {(item.text or '').strip().casefold() for item in props.findall('RegisterRecords/Item')}
                    known = stamp, refs, props.findtext('ObjectBelonging') == 'Adopted'
            except FileNotFoundError:
                yield label, path, None, False
                continue
            except (OSError, ValueError, SyntaxError):
                if damaged is None:
                    raise
                damaged.append(label)
                continue
            seen[document_key] = known
            yield label, path, *known[1:]
        self._movements = seen

    def register_recorders(self, fqns):
        """Reverse the saved document movements for a batch of registers in this project."""
        matches = {fqn.casefold(): [] for fqn in fqns}
        for label, _, refs, _ in self._document_movements():
            for register_key in (refs or set()) & matches.keys():
                matches[register_key].append(f'Document.{label}')
        return {fqn: matches[fqn.casefold()] for fqn in fqns}

    def relations(self, rel, kind, writer=nullcontext()):
        """Read explicit memberships, never compute effective role permissions."""
        sources = {
            'DocumentJournal': ('', 'DocumentJournal/Properties/RegisteredDocuments/Item'),
            'Sequence': ('', 'Sequence/Properties/Documents/Item'),
            'FunctionalOption': ('', 'FunctionalOption/Properties/Content/Object'),
            'ExchangePlan': ('/Ext/Content.xml', 'Item'),
            'Role': ('/Ext/Rights.xml', 'object'),
        }
        if kind != 'Document' and kind not in sources:
            raise ValueError(tr('Неизвестный вид связи'))
        with writer:
            source=xml(self.path(rel))[0]
        name=source.findtext('Properties/Name')
        if not name or source.tag not in LABELS:
            raise ValueError(tr('Нет имени объекта'))
        address=f'{source.tag}.{name}'
        key=address.casefold()
        needle=address.encode()
        result=[]
        missing=0
        if kind=='Document':
            damaged=[]
            for label, path, refs, adopted in self._document_movements(damaged):
                if refs is None:
                    missing+=1
                elif key in refs:
                    result.append(dict(name=label,target=path,detail=tr('Заимствован') if adopted else ''))
            return dict(items=result,missing=missing,damaged=damaged)
        suffix,query=sources[kind]
        for label, path in self._relation_members(kind, writer):
            try:
                if kind == 'Role':
                    rights_path = path[:-4] + suffix
                    with writer:
                        raw = self.path(rights_path).read_bytes()
                    root = role_xml(raw, rights_path, needle, key)
                    if root is None:
                        continue
                else:
                    root=xml(self.path(path[:-4]+suffix if suffix else path))
            except FileNotFoundError:
                missing+=1
                continue
            for item in root.iterfind(query):
                if kind=='Role':
                    ref=item.findtext('name')
                elif kind=='ExchangePlan':
                    ref=item.findtext('Metadata')
                else:
                    ref=item.text
                if (ref or '').strip().casefold()!=key:
                    continue
                detail=''
                if kind=='Role':
                    detail=', '.join((right.findtext('name') or '')+' — '+
                                     (tr('да') if right.findtext('value')=='true' else tr('нет'))
                                     for right in item.findall('right'))
                elif kind=='ExchangePlan':
                    detail=tr("Авторегистрация — {get}", {'get': ({'Allow':tr('разрешена'),'Deny':tr('запрещена')}.get(
                        item.findtext('AutoRecord'),item.findtext('AutoRecord','')))})
                result.append(dict(name=label,target=path,detail=detail))
                break
        return dict(items=result,missing=missing)

    def children(self, rel, raw=None):
        file=self.path(rel)
        if file.suffix.lower()!='.xml': raise ValueError(tr('Требуется описание метаданных'))
        obj=xml(file if raw is None else raw)[0]
        data=self.support
        uid=obj.get('uuid','').lower()
        parent=(data.mode(uid),uid)
        base=rel[:-4]
        result=self.modules(base,obj.tag)
        if obj.tag == "Document":
            records = [item.text.strip().partition(".")[2] for item in
                       obj.findall("Properties/RegisterRecords/Item") if item.text]
            for module in result:
                if module["path"].endswith("/ObjectModule.bsl"):
                    module["registerRecords"] = records
        if obj.tag in ('Form','CommonForm'):
            result=self.form_nodes(base)
            self.mark_tree(result,data,parent)
            return result
        def inline(parent,base,ref):
            groups=defaultdict(list)
            for child,child_ref in indexed(parent,ref,'ChildObjects'):
                t=child.tag
                name=child.findtext('Properties/Name') or (child.text or '').strip()
                if not name: continue
                dest=base+'/'+object_path(t,name)[:-4]
                if t=='Form':
                    n=node(name,t,path=dest+'.xml',children=self.form_nodes(dest))
                    if obj.tag in ('Document', 'Catalog'):
                        ref_name = f"{obj.tag}.{obj.findtext('Properties/Name')}.Form.{name}"
                        n['defaults'] = [p.tag for p in obj.findall('Properties/*')
                                         if p.tag.startswith('Default') and p.tag.endswith('Form')
                                         and (p.text or '').casefold() == ref_name.casefold()]
                    if obj.tag == 'Document':
                        n['defaultObjectForm'] = 'DefaultObjectForm' in n['defaults']
                        n['posting']=obj.findtext('Properties/Posting')=='Allow'
                elif t in ('Template','Subsystem') or not len(child):
                    n=node(name,t,path=dest+'.xml')
                else:
                    kids=inline(child,dest,child_ref)
                    if t=='Command': kids+=self.modules(dest,t)
                    props=child.find('Properties')
                    n=node(name,t,owner=rel,ref=child_ref,xml=ET.tostring(child,encoding='unicode'))
                    n['_uid']=child.get('uuid','').lower()
                    if kids:
                        n['children']=kids
                    if props is not None:
                        data_type=type_summary(props)
                        if data_type:
                            n['dataType']=data_type
                        for key, path in (('length', 'StringQualifiers/Length'), ('digits', 'NumberQualifiers/Digits')):
                            value = props.findtext('Type/' + path)
                            if value:
                                n[key] = value
                        if props.findtext('MultiLine') == 'true':
                            n['multiline'] = True
                        n['synonym']=localized(props,'Synonym')
                        if props.findtext('FillChecking')=='ShowError':
                            n['required']=True
                        names=(n['synonym'] or name,data_type,localized(props,'ToolTip'))
                        n['tip']='\n'.join(part for part in names if part)[:512]
                if child.findtext("Properties/ObjectBelonging") == "Adopted":
                    n["extensionOrigin"] = "borrowed"
                elif "path" in n and obj.findtext("Properties/ObjectBelonging") == "Adopted":
                    self.mark_adoption(n)
                groups[t].append(n)
            if parent is obj and obj.tag in ('Document', 'Catalog'):
                for kind in ('Attribute', 'TabularSection', 'Form', 'Command', 'Template'):
                    groups.setdefault(kind, [])
            if parent is obj and obj.tag.endswith("Register"):
                for kind in ("Dimension", "Resource", "Attribute"):
                    groups.setdefault(kind, [])
            if obj.tag in ('HTTPService', 'WebService'):
                return [item for items in groups.values() for item in items]
            return [group(t,groups[t]) for t in sorted(groups,key=lambda t:SECTION_ORDER.get(t,999))]
        result.extend(inline(obj,base,'0.0'))
        # Keep the query properties with the attribute group. A refreshed or draft
        # branch then replaces the fields and their table options in one step.
        attributes = next((g for g in result if g.get("type") == "Attribute"), None)
        if attributes is not None and obj.tag in ("Catalog", "InformationRegister", "AccumulationRegister"):
            props = obj.find("Properties")
            if props is not None:
                if obj.tag == "Catalog":
                    attributes["queryOptions"] = dict(isHierarchical=props.findtext("Hierarchical") == "true",
                                                      hasOwner=props.find("Owners/Item") is not None)
                elif obj.tag == "InformationRegister":
                    period = props.findtext("InformationRegisterPeriodicity") or props.findtext("Periodicity")
                    attributes["queryOptions"] = dict(isPeriodic=period not in ("Nonperiodical", "Nonperiodic"),
                                                      recorder=props.findtext("WriteMode") == "RecorderSubordinate")
                else:
                    attributes["queryOptions"] = dict(registerTypeKind=props.findtext("RegisterType", ""))
        ext=self.path(base+'/Ext/X.xml').parent
        template = obj.findtext('Properties/TemplateType') if obj.tag in ('Template','CommonTemplate') else None
        for file, kind, label in templates.entries(template, ext):
            result.append(node(label, kind, path=base+'/Ext/'+file, exists=(ext/file).is_file()))
        if obj.tag == 'XDTOPackage' and len(Path(rel).parts) == 2:
            result.append(node(tr('Пакет XDTO'), 'xdto', path=base+'/Ext/Package.bin', exists=(ext/'Package.bin').is_file()))
        role = obj.tag == 'Role' and len(Path(rel).parts)==2
        if role:
            result.append(node(tr('Права'),'rights',path=base+'/Ext/Rights.xml',exists=(ext/'Rights.xml').is_file()))
        exchange = obj.tag == 'ExchangePlan' and len(Path(rel).parts) == 2
        if exchange:
            result.append(node(tr(EXTRAS['Content']), 'exchange', path=base+'/Ext/Content.xml',
                               exists=(ext/'Content.xml').is_file()))
        predefined = obj.tag in PREDEFINED and len(Path(rel).parts) == 2
        if predefined:
            result.append(node(tr(EXTRAS['Predefined']), 'predefined', path=base+'/Ext/Predefined.xml',
                               exists=(ext/'Predefined.xml').is_file()))
        for f in sorted(ext.glob('*.xml')):
            if f.name == 'Template.xml' and template in templates.SCHEMES:
                continue
            if exchange and f.stem.lower() == 'content':
                continue
            if (predefined and f.stem.lower() == 'predefined') or (role and f.stem.lower()=='rights'):
                continue
            if (f.stem in ('Template','CommonTemplate') and obj.tag in ('Template','CommonTemplate')
                    and f.is_file()):
                label, kind = {
                    'SpreadsheetDocument': (tr('Табличный документ'), 'sheet'),
                    'DataCompositionSchema': (tr('Схема компоновки данных'), 'dcs'),
                }.get(obj.findtext('Properties/TemplateType'), (tr(EXTRAS['Template']), 'xml'))
                result.append(node(label, kind, path=f.relative_to(self.root).as_posix()))
            elif f.stem in EXTRAS and f.is_file():
                result.append(node(EXTRAS[f.stem] if f.stem == 'Help' else tr(EXTRAS[f.stem]),'xml',path=f.relative_to(self.root).as_posix()))
        self.mark_tree(result,data,parent)
        return result

    def form_nodes(self,base):
        result=[]
        # The tree shows a form with a layout as one row. A module without a layout opens only from its own row.
        layout=self.path(base+"/Ext/Form.xml").is_file()
        for name,label,kind in [('Form/Module.bsl',tr('Модуль формы'),'bsl'),('Form.xml',tr('Описание формы'),'xml')]:
            rel=f'{base}/Ext/{name}'
            if self.path(rel).is_file() or kind=="bsl" and layout:
                result.append(node(label,kind,path=rel,inline=layout))
        return result

    def inline_picture(self, rel, name, filename):
        ext = Path(filename).suffix[1:].lower()
        if ext not in PICTURE_TYPES:
            return None
        try:
            path = safe_file(self.root, picture_path(rel, name, filename))
            if path.stat().st_size <= 256 * 1024:
                return "data:image/" + PICTURE_TYPES[ext] + ";base64," + base64.b64encode(path.read_bytes()).decode("ascii")
        except (OSError, ValueError):
            return None

    def _title_pictures(self, wanted):
        """Look up UUIDs in this dump only. A namesake in another dump is not a match."""
        if self.external or not wanted:
            return {}
        result = {}
        # The support index is optional and can be stale. Verify hits against descriptors.
        for ref, uid in self.support.names.items():
            if uid in wanted and ref.startswith("CommonPicture."):
                obj = self.preview_object(ref.partition(".")[2], "CommonPicture")
                if obj is not None and obj.get("uuid", "").lower() == uid:
                    result[uid] = ref
                    if wanted <= result.keys():
                        return result
        folder = self.root / "CommonPictures"
        try:
            if folder.resolve() != folder:
                return result
            with os.scandir(folder) as entries:
                for item in entries:
                    if not item.name.endswith(".xml") or not item.name[:-4].isidentifier():
                        continue
                    name = item.name[:-4]
                    try:
                        if not item.is_file(follow_symlinks=False):
                            continue
                        info = item.stat(follow_symlinks=False)
                    except OSError:
                        continue
                    stamp = info.st_mtime_ns, info.st_size, info.st_ino
                    previous, uid = self._preview_picture_ids.get(name, (None, None))
                    if previous != stamp:
                        obj = self.preview_object(name, "CommonPicture")
                        uid = obj.get("uuid", "").lower() if obj is not None else None
                        if uid:
                            self._preview_picture_ids[name] = stamp, uid
                    if uid in wanted:
                        result[uid] = "CommonPicture." + name
                        if wanted <= result.keys():
                            break
        except (OSError, RuntimeError):
            pass
        return result

    def preview_picture(self, ref):
        # 只读取导出目录中的固定资源，不展开外部压缩包。
        if self.external or not re.fullmatch(r'CommonPicture\.\w+', ref):
            return None
        folder = self.root / 'CommonPictures' / ref.split('.')[1] / 'Ext' / 'Picture'
        limit = 256 * 1024
        for ext in (*PICTURE_TYPES, 'zip'):
            try:
                candidate = folder / ('Picture.' + ext)
                if not candidate.is_file():
                    continue
                path = candidate.resolve(strict=True)
                if not path.is_relative_to(self.root) or path.stat().st_size > limit:
                    continue
                if ext == 'zip':
                    with zipfile.ZipFile(path) as archive:
                        # 旧版资源包按屏幕密度命名，实际文件名由清单决定。
                        variant = '100.png'
                        if variant not in archive.namelist():
                            with archive.open('manifest.xml') as manifest:
                                variants = xml(manifest.read(limit + 1)).findall('PictureVariant')
                            files = {n.casefold(): n for n in archive.namelist()}
                            names = {}
                            for v in sorted(variants, key=lambda row: bool(row.get('interfaceVariant'))):
                                name = files.get(v.get('name', '').casefold())
                                if name and Path(name).suffix[1:].lower() in PICTURE_TYPES:
                                    names.setdefault(v.get('screenDensity'), name)
                            variant = next((names[k] for k in ('ldpi','aldpi','mdpi','hdpi','bldpi','amdpi','xdpi','udpi')
                                            if k in names), 'Picture.png')
                        with archive.open(variant) as entry:
                            data = entry.read(limit+1)
                    ext = Path(variant).suffix[1:].lower()
                else:
                    data = path.read_bytes()
                if len(data) <= limit:
                    mime = PICTURE_TYPES[ext]
                    return 'data:image/' + mime + ';base64,' + base64.b64encode(data).decode('ascii')
            except (OSError, KeyError, RuntimeError, ValueError, EOFError, ET.ParseError, LookupError, zipfile.BadZipFile, zlib.error):
                continue
        return None

    def preview_xml(self, path, *, limited=False):
        stat = path.stat()
        if stat.st_size > 1024 * 1024:
            return None if limited else xml(path)
        stamp = (stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)
        with self._preview_lock:
            root = self._preview_xml(path, stamp)
        # При объединении расширения с основной конфигурацией дерево дополняется на месте.
        return deepcopy(root)

    def preview_object(self, ref, kind):
        if self.external or not re.fullmatch(r'\w+', ref) or not re.fullmatch(r'\w+', kind):
            return None
        try:
            path = self.path(object_path(kind, ref))
            root = self.preview_xml(path, limited=True)
            return root.find(kind) if root is not None else None
        except (OSError, ValueError, ET.ParseError, LookupError):
            return None

    def preview_properties(self, ref, kind):
        # 表单只保存引用，样式和公共命令必须从当前配置读取。
        obj = self.preview_object(ref, kind)
        return obj.find('Properties') if obj is not None else None

    def preview_colors(self, refs):
        colors = {}
        for ref in set(refs):
            if not ref.startswith('style:'):
                continue
            props = self.preview_properties(ref[6:], 'StyleItem')
            if props is not None and props.findtext('Type') == 'Color':
                colors[ref] = props.findtext('Value', '').strip()
        return colors

    def preview_configuration(self):
        with self._preview_config_lock:
            file = self.path("Configuration.xml")
            from sync_hashes import stamp_reader
            probe = stamp_reader(self.root)
            stamp = probe(str(file)) if probe else None
            previous, config = self._preview_config
            if not stamp or stamp != previous:
                config = PreviewConfiguration(xml(file))
                self._preview_config = (stamp if stamp and probe(str(file)) == stamp else None), config
            return config

    def document_bases(self):
        return self.form_bases.snapshot(self)[0]

    def _command_owners(self):
        def stamp(file):
            try:
                info = file.stat()
                return info.st_mtime_ns, info.st_size, info.st_ino
            except OSError:
                return None

        def folders():
            return {kind for kind in LABELS if (self.root / plural(kind)).is_dir()}

        # 全局命令既有公共命令也有对象下的命令。索引只用于定位文件，实际属性取自当前配置。
        index = self.root / 'ConfigDumpInfo.xml'
        current = stamp(index), stamp(self.root / 'Configuration.xml')
        previous, present, files = self._preview_owners
        if current == previous and (present is None or present == folders()):
            return files
        names = self.support.names
        if not names and index.is_file() and index.resolve() == index:
            info = Support()
            info.index(index)
            names = info.names
        if names:
            present = None
            owners = dict.fromkeys(tuple(parts[:2]) for key in names
                                   if (key.startswith('CommonCommand.') or '.Command.' in key) and
                                   (parts := key.split('.')) and
                                   ((len(parts) == 2 and parts[0] == 'CommonCommand') or
                                    (len(parts) == 4 and parts[2] == 'Command')))
        else:
            cfg = self.path('Configuration.xml')
            if not cfg.is_file():
                return ()
            # 部分导出可能只包含极少对象。先按类型过滤缺失目录，避免每次刷新都解析所有文件路径。
            present = folders()
            owners = [(kind, name) for kind, name in self.preview_configuration().objects if kind in present]
        files = [(kind, name, object_path(kind, name)) for kind, name in owners
                 if re.fullmatch(r'\w+', kind) and re.fullmatch(r'\w+', name)]
        # 索引可能只是暂时被占用。此时用配置文件得到的列表不能缓存。
        if names or current[0] is None:
            self._preview_owners = current, present, files
        return files

    def _command_files(self):
        import reader_core

        owners = self._command_owners()
        read = None if self.external else getattr(reader_core.core, "form_files", None)
        for start in range(0, len(owners), 256):
            batch, missing = [], []
            for kind, name, rel in owners[start:start + 256]:
                try:
                    stat = os.stat(os.path.join(self.root, rel))
                except OSError:
                    continue
                stamp = (stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)
                cached = self._preview_commands.get(rel)
                commands = cached[1] if cached and cached[0] == stamp else None
                batch.append((kind, name, rel, stamp, commands))
                if commands is None and re.fullmatch(r'\w+/\w+\.xml', rel):
                    missing.append(rel)
            # 保留描述文件的顺序，只并行读取未缓存的文件。
            contents = {}
            if read and len(missing) >= 8:
                rows = read(self.root, missing, 4 * 1024 * 1024, False)
                contents = {rel: bytes(row[1]) for rel, row in zip(missing, rows, strict=True) if row and row[0]}
            for item in batch:
                yield *item, contents.get(item[2])

    def important_commands(self):
        for kind, name, rel, stamp, cached, raw in self._command_files():
            try:
                if cached is not None:
                    yield from cached
                    continue
                commands = []
                if raw is None:
                    raw = self.path(rel).read_bytes()
                if b'FormCommandBarImportant' in raw:
                    owner = xml(raw).find(kind)
                    if owner is None:
                        continue
                    for props in owner.findall('Properties' if kind == 'CommonCommand' else 'ChildObjects/Command/Properties'):
                        if props.findtext('Group') != 'FormCommandBarImportant':
                            continue
                        key = kind + '.' + name
                        if kind != 'CommonCommand':
                            key += '.Command.' + props.findtext('Name', '')
                        types = [e.text for e in props.findall('CommandParameterType/*') if e.text]
                        commands.append((key, types, localized(props, 'Synonym') or props.findtext('Name', ''),
                                         props.findtext('Picture/Ref'), props.findtext('Representation', 'Auto')))
                self._preview_commands[rel] = (stamp, commands)
                yield from commands
            except (OSError, ValueError, ET.ParseError, LookupError):
                continue

    def preview_interface(self, rel):
        from configuration_fields import compatibility_modes

        # У расширения важен режим основной конфигурации, в том числе для собственных форм.
        base = getattr(self, "base_dump", self)
        if self.external or base is None:
            return "taxi"
        try:
            props = base.preview_configuration().properties
        except (OSError, ValueError, ET.ParseError, LookupError):
            return "taxi"
        if props is None or props.find("ConfigurationExtensionPurpose") is not None:
            return "taxi"
        mode = props.findtext("InterfaceCompatibilityMode")
        if mode in ("Version8_2", "Version8_2EnableTaxi"):
            return "legacy"
        compatibility = props.findtext("CompatibilityMode")
        if compatibility not in compatibility_modes(True) or (
                compatibility.startswith(("Version8_1", "Version8_2")) or
                re.fullmatch(r"Version8_3_[1-6]", compatibility)):
            return "taxi"
        if mode == "Version8_5":
            return "dark" if props.findtext("ClientApplicationTheme", "").lower() == "dark" else "light"
        if mode not in ("Version8_5EnableTaxi", "TaxiEnableVersion8_5"):
            return "taxi"

        # В двойном режиме учитываем только явный выбор в дескрипторе формы.
        default = "light" if mode == "Version8_5EnableTaxi" else "taxi"
        descriptor = rel.removesuffix("/Ext/Form.xml") + ".xml"
        selected = None
        for dump in (self, base):
            try:
                form = xml(dump.path(descriptor))
            except (OSError, ValueError, ET.ParseError, LookupError):
                break
            selected = form.findtext("*/Properties/UseInInterfaceCompatibilityMode")
            # У заимствованной формы это свойство остаётся в основной конфигурации.
            if selected or form.findtext("*/Properties/ObjectBelonging") != "Adopted":
                break
        return {"Version85": "light", "Taxi": "taxi"}.get(selected, default)

    def form(self, rel, raw=None, *, source=..., picture_sources=None, copied=None, minimal=False, preview=None,
             defer_bases=False, first_view=False, defer_pictures=False):
        root=xml(self.path(rel) if raw is None else raw)
        if root.tag!='Form': raise ValueError(tr('Нет описания управляемой формы'))
        reader = self
        if root.find('BaseForm') is not None:
            import extension_forms
            if source is ...:
                source = extension_forms.original(self, rel)
            if source is not None:
                reader = extension_forms.Preview(self, source, root, minimal)
        commands={x.get('name'):x for x in root.findall('Commands/Command')}
        pictures={}
        title_images = {}
        fonts = {}
        color_refs = set()
        common_commands = {}
        defined = {}
        attributes = {a.get('name'): a for a in root.findall('Attributes/Attribute')}
        lengths = {}
        list_sources = {}
        column_widths = {}
        column_types = {}
        column_titles = {}
        bindings = {path.text for path in root.iter('DataPath')}
        if minimal:
            bindings.update(path.text for path in reader.original.iter('DataPath'))

        def definition(type_name):
            if type_name not in defined:
                defined[type_name] = reader.preview_properties(type_name.split('.', 1)[1], 'DefinedType')
            return defined[type_name]

        def column_type(key, props):
            # 表单值表的列直接声明类型，动态列表的列从主表取得类型，两者共用数字精度规则。
            seen = set()
            while props is not None:
                if type_summary(props) == TYPE_NAMES['Date']:
                    column_types[key] = dict(dataType=TYPE_NAMES['Date'])
                    return
                length = props.findtext('Type/StringQualifiers/Length', '')
                single = len(props.findall('Type/Type') + props.findall('Type/TypeSet')) == 1
                if single and length.isdecimal() and len(length) <= 10:
                    column_types[key] = dict(length=int(length))
                    return
                number = props.find('Type/NumberQualifiers')
                if number is not None:
                    digits = number.findtext('Digits', '')
                    if digits.isdecimal() and len(digits) <= 2 and int(digits):
                        column_types[key] = dict(digits=int(digits))
                        column_widths[key] = (int(digits) + (number.findtext('FractionDigits', '0') != '0')
                                              + (number.findtext('AllowedSign') != 'Nonnegative'))
                    return
                declared = props.findtext('Type/TypeSet', '')
                if not declared.startswith('cfg:DefinedType.') or declared in seen:
                    return
                seen.add(declared)
                props = definition(declared)

        def list_source(attr):
            # 动态列表可以引用其他对象。列标题和数字精度来自主表，不能从控件名称推断。
            name = attr.get('name', '')
            import dynamic_list
            data = dynamic_list.settings(attr)
            kind, _, source = data["table"].partition('.')
            if first_view:
                list_sources[name] = dict(kind=kind, source=source)
                return
            import list_sections
            list_sources[name] = dict(kind=kind, source=source, settings=data, sections=list_sections.describe(attr),
                                      userSettings=list_sections.user_settings(attr))
            settings = attr.find('Settings')
            if settings is None:
                return
            obj = reader.preview_object(source, kind)
            if obj is not None:
                for props in obj.findall('ChildObjects/Attribute/Properties'):
                    key = name + '.' + props.findtext('Name', '')
                    if key not in bindings:
                        continue
                    column_titles[key] = localized(props, 'Synonym')
                    column_type(key, props)
            for field in settings.findall('Field'):
                title = localized(field, 'title')
                path = field.findtext('dataPath') or field.findtext('field')
                if title and path:
                    column_titles[name + '.' + path] = title

        for attr in attributes.values():
            if attr.findtext('Type/Type', '').split(':')[-1] == 'DynamicList':
                list_source(attr)
            if first_view:
                continue
            for column in attr.findall('Columns/Column'):
                key = attr.get('name', '') + '.' + column.get('name', '')
                if key in bindings:
                    column_type(key, column)

        def base_types(type_name):
            result, seen, pending = set(), set(), [type_name]
            while pending:
                current = pending.pop()
                if not current.startswith('cfg:DefinedType.'):
                    result.add(current)
                elif current not in seen:
                    seen.add(current)
                    props = definition(current)
                    if props is not None:
                        pending.extend(e.text for e in props.findall('Type/*')
                                       if e.tag in ('Type', 'TypeSet') and e.text)
            return result

        def style_font(ref):
            if not ref.startswith('style:'):
                return None
            if ref not in fonts:
                fonts[ref] = reader.preview_properties(ref[6:], 'StyleItem')
            props = fonts[ref]
            if props is not None and props.findtext('Type') == 'Font':
                return props.find('Value')

        color_keys = ('BackColor', 'TextColor', 'TitleTextColor', 'TitleBackColor', 'BorderColor')

        def item_picture(item, key="Picture"):
            if item is None:
                return ""
            filename = item.findtext("Picture/Abs") if key == "Picture" else None
            ref = item.findtext(key + "/Ref", "")
            if filename and item.get("name"):
                folder = picture_folder(item)
                ref = "Items." + folder if folder else "Commands." + filename
                if preview is not None:
                    preview.setdefault("inline", {})[ref] = "@item:" + item.get("name") + "/" + filename
                if ref not in pictures and len(pictures) < 128:
                    original = picture_sources.get(folder, folder) if picture_sources else folder
                    data = copied.get((folder, filename)) if copied else None
                    if data is None:
                        pictures[ref] = reader.inline_picture(rel, original, filename)
                    else:
                        mime = PICTURE_TYPES.get(Path(filename).suffix[1:].lower())
                        pictures[ref] = ("data:image/" + mime + ";base64," + base64.b64encode(data).decode("ascii")
                                         if mime and len(data) <= 256 * 1024 else None)
            elif ref and ref not in pictures and len(pictures) < 128:
                # FormContext resolves common pictures together with automatic commands.
                # Reserve the slot so the same inline images fit in both documents.
                pictures[ref] = None if defer_pictures else reader.preview_picture(ref)
            return ref

        def control_pictures(x, command, fields):
            formatted = x.find("Title[@formatted='true']")
            if formatted is not None:
                fields['formattedTitle']=True
                for content in formatted.findall("item/content"):
                    for match in TITLE_IMAGE.finditer(content.text or ""):
                        if len(pictures) >= 128:
                            break
                        key = match[1]
                        pictures[key] = None
                        title_images[key] = key[2:].lower()
            if command is not None:
                fields['commandRepresentation']=command.findtext('Representation','Auto')
            own = item_picture(x)
            inherited = item_picture(command)
            if x.find("HeaderPicture") is not None:
                fields["HeaderPicture"] = item_picture(x, "HeaderPicture")
            if x.tag in ("PictureField", "InputField"):
                key = "ValuesPicture" if x.tag == "PictureField" else "ChoiceButtonPicture"
                reference = item_picture(x, key)
                if reference:
                    fields[key] = reference
            if own or inherited:
                fields.update(picture=own or inherited, ownPicture=own, commandPicture=inherited)

        parts = {}

        def control(x,ref):
            n=x.get('name','')
            data=x.findtext('DataPath','')
            command_name = x.findtext('CommandName', '')
            cmd = command_name.split('.')[-1]
            command = commands.get(cmd) if command_name == 'Form.Command.' + cmd else None
            if reader is not self and command_name == "0":
                cmd = ""
            title = localized(x, 'Title')
            if reader is not self and command_name.count(".") == 3 and ".Command." in command_name:
                kind, owner_name, _, key = command_name.split(".")
                if kind != "Form":
                    obj = reader.preview_object(owner_name, kind)
                    if obj is not None:
                        command = next((p for p in obj.findall("ChildObjects/Command/Properties")
                                        if p.findtext("Name") == key), None)
            if command_name == 'CommonCommand.' + cmd:
                if cmd not in common_commands:
                    common_commands[cmd] = reader.preview_properties(cmd, 'CommonCommand')
                command = common_commands[cmd]
            if first_view:
                control_pictures(x, command, {})
                for child, child_ref in indexed(x, ref):
                    if child.get("name") and (child.tag == "AutoCommandBar" or child.tag.endswith("Addition")):
                        parts[child.get("name")] = child_ref
                return dict(ref=ref, name=n, children=[control(c, r) for c, r in indexed(x, ref, "ChildItems")],
                            bar=[control(c, r) for c, r in indexed(x, ref, "AutoCommandBar", "ChildItems")])
            if command is not None and not title:
                title = localized(command, 'Title') or localized(command, 'Synonym')
            fields={k:x.findtext(k) for k in ('Group','Representation','ShowTitle','TitleLocation','Visible',
                'ReadOnly','MultiLine','Width','Height','HorizontalStretch','DefaultButton','CheckBoxType',
                'ChoiceButton','DropListButton','Hyperlink','Hiperlink','ShowInHeader','Header','Enabled',
                'LocationInCommandBar','CommandSource','CommandName','CommandBarLocation','AutoMarkIncomplete',
                'HeaderHorizontalAlign','FixingInTable','AutoWidthInTable',
                'ListChoiceMode',*color_keys,'HorizontalAlign','ChildItemsWidth',
                'United','HorizontalSpacing','VerticalSpacing','ButtonImportance',
                'VerticalAlign','ThroughAlign','GroupVerticalAlign','TitleDataPath',
                'PagesRepresentation','VerticalStretch','MaxWidth','AutoMaxWidth','TitleHeight','OpenButton','Autofill',
                'MinWidth','MaxHeight','AutoMaxHeight','Behavior','Collapsed','ControlRepresentation','ShowLeftMargin','HorizontalLocation','GroupHorizontalAlign',
                'SpinButton','ClearButton','ToolTipRepresentation','SearchStringLocation','ViewStatusLocation',
                'ColumnsCount','RadioButtonType','HorizontalScrollBar','VerticalScrollBar','ScrollOnCompress',
                'SearchControlLocation','HeightControlVariant','HeightInTableRows','MaxRowsCount','HeaderHeight',
                'ChoiceButtonRepresentation','CreateButton','ChangeRowSet','ChangeRowOrder','ChoiceMode',
                'RowPictureDataPath','PictureSize','RepresentationInContextMenu','Footer',
                'ChildrenAlign','ChildItemsTitleLocation','ScaleVariant') if x.find(k) is not None}
            if localized(x, 'ExtendedTooltip/Title').strip():
                fields['hasExtendedTooltip'] = True
            if x.findtext('UserVisible/Common') == 'false':
                fields['userHidden'] = True
            if x.tag == 'Table':
                for i, addition in enumerate(x):
                    if addition.tag in ('SearchStringAddition', 'SearchControlAddition', 'ViewStatusAddition'):
                        fields[addition.tag] = dict(ref=f'{ref}.{i}', Visible=addition.findtext('Visible', 'true'))
            if x.tag == 'InputField' and data in attributes:
                target = attributes[data].findtext('Type/Type', '')
                if target.startswith('cfg:CatalogRef.'):
                    if target not in lengths:
                        props = reader.preview_properties(target.split('.', 1)[1], 'Catalog')
                        lengths[target] = {}
                        if props is not None:
                            key = 'CodeLength' if props.findtext('DefaultPresentation') == 'AsCode' else 'DescriptionLength'
                            lengths[target]['presentationLength'] = props.findtext(key)
                            # 仅允许按编码输入的目录才需要为完整编码预留空间。
                            if any((f.text or '').endswith('.StandardAttribute.Code')
                                   for f in props.findall('InputByString/Field')):
                                lengths[target]['inputCodeLength'] = props.findtext('CodeLength')
                    fields.update(lengths[target])
            color_refs.update(fields[key] for key in color_keys if key in fields)
            control_pictures(x, command, fields)
            for key in ('InputHint','NonselectedPictureText','EditFormat','Format','ToolTip','FooterText'):
                if x.find(key) is not None:
                    fields[key]=localized(x,key)
            if x.find('CommandSet') is not None:
                fields['excluded']=[a.text for a in x.findall('CommandSet/ExcludedCommand')]
            font=x.find('Font')
            if font is not None:
                value = style_font(font.get('ref', ''))
                attrs = {**(value.attrib if value is not None else {}), **font.attrib}
                fields['font'] = {k:attrs[k] for k in ('faceName','height','bold','italic','underline','strikeout') if k in attrs}
                if value is None and font.get("ref", "").startswith("style:"):
                    fields["font"]["style"] = font.get("ref")[6:]
            if x.tag=='RadioButtonField':
                fields['choices']=[localized(item,'Value/Presentation') or localized(item,'Presentation')
                                   for item in x.findall('ChoiceList/Item')]
            for i,child in enumerate(x):
                if child.tag=='AutoCommandBar':
                    fields['barRef']=f'{ref}.{i}'
                    fields['autofill']=child.findtext('Autofill')!='false'
                    break
            return dict(kind=x.tag,ref=ref,name=n,title=title,data=data,cmd=cmd,**fields,
                        children=[control(c,r) for c,r in indexed(x,ref,'ChildItems')],
                        bar=[control(c,r) for c,r in indexed(x,ref,'AutoCommandBar','ChildItems')])
        layout=control(root,'0')
        if minimal:
            reader.source_controls(layout, control)
        layout["previewInterface"] = self.preview_interface(Path(rel).as_posix())
        if reader is not self:
            layout["previewAttributes"] = extension_forms.preview_attributes(attributes)
        layout['listSources'] = list_sources
        layout['columnWidths'] = column_widths
        layout['columnTypes'] = column_types
        main_type = main_name = ''
        for attr in root.findall("Attributes/Attribute"):
            if attr.findtext("MainAttribute")=="true":
                main_name = attr.get('name', '')
                main_type = attr.findtext("Type/Type","")
                if main_type.startswith("cfg:CatalogObject."):
                    layout["catalogMain"] = main_name
                break
        if not self.external and (main_type.startswith("cfg:DocumentObject.") or
                                  any(info["kind"] == "Document" for info in list_sources.values())):
            target = main_type.replace("cfg:DocumentObject.", "Document.", 1)
            if first_view or defer_bases:
                layout["pendingBases"] = target
            bases = set() if first_view or defer_bases else reader.document_bases()
            layout["canCreateBasedOn"] = target in bases
            for info in list_sources.values():
                info["canCreateBasedOn"] = f"{info['kind']}.{info['source']}" in bases
        # 对象表单的 Form 来源也包含重要命令，独立全局命令组只决定它们的显示位置。
        forms = (root, reader.original) if minimal else (root,)
        autofill = (root.findtext('AutoCommandBar/Autofill') != 'false' if first_view else layout.get('autofill'))
        form_source = 'Object.' in main_type and (autofill or any(
            group.findtext('CommandSource') == 'Form' for form in forms for group in form.findall('AutoCommandBar//ButtonGroup')))
        global_source = any(g.findtext('CommandSource') == 'FormCommandPanelGlobalCommands' and
                            not g.findall('ChildItems/*') for form in forms for g in form.iter('ButtonGroup'))
        # Without a dump index important_commands may visit every descriptor.
        # The preview resolves automatic commands after placement.
        automatic = not self.external and (form_source or (global_source and ('Object.' in main_type or list_sources)))
        if first_view and automatic:
            # 自动命令会重新分组。只显示第一组之前位置固定的按钮。
            layout["leadingButtons"] = []
            for item in root.findall('AutoCommandBar/ChildItems/*'):
                if item.tag != 'Button':
                    break
                layout["leadingButtons"].append(item.get('name', ''))
        if not first_view and automatic:
            targets = {}
            if 'Object.' in main_type:
                layout['globalCommands'] = []
                targets[main_type.replace('Object.', 'Ref.', 1)] = layout['globalCommands']
            for info in list_sources.values():
                if info['source']:
                    target = f"cfg:{info['kind']}Ref.{info['source']}"
                    info['globalCommands'] = targets.setdefault(target, [])
            excluded = {e.text for form in forms for e in form.iter('CommandName')}
            excluded.update(e.text for e in root.findall('CommandSet/ExcludedCommand'))
            excluded.update(i.findtext('Command') for i in root.findall('CommandInterface/CommandBar/Item')
                            if i.findtext('Visible/Common', i.findtext('DefaultVisible')) == 'false')
            for key, types, title, picture, mode in reader.important_commands():
                matches = targets.keys() & set().union(*(base_types(t) for t in types))
                if key in excluded or not matches:
                    continue
                for target in matches:
                    targets[target].append(dict(kind='Button', CommandName=key, title=title,
                                                picture=picture, Representation=mode))
                if picture and picture not in pictures and len(pictures) < 128:
                    pictures[picture] = reader.preview_picture(picture)
        if title_images:
            base = reader.base if reader is not self else getattr(self, "base_dump", None)
            for dump in (self, base):
                if dump is None:
                    continue
                refs = dump._title_pictures({uid for key, uid in title_images.items() if not pictures[key]})
                for key, uid in title_images.items():
                    if uid in refs:
                        pictures[key] = dump.preview_picture(refs[uid])
        layout['pictures']={key:value for key,value in pictures.items() if value}
        layout['styleColors'] = reader.preview_colors(color_refs)
        column_titles.update({a.get('name','')+'.'+c.get('name',''):localized(c,'Title')
                              for a in attributes.values() for c in a.findall('Columns/Column') if localized(c,'Title')})
        layout['columnTitles'] = column_titles
        owner_path=Path(rel).as_posix().partition('/Forms/')
        type_sources = [root]
        source = attribute_source(attributes[main_name]) if main_name in attributes else None
        if source and not self.external and source[1].isidentifier():
            owner = self.path(object_path(*source))
        else:
            owner = self.path(owner_path[0]+'.xml') if owner_path[1] else None
        owner_xml = None
        if owner is not None:
            owner_xml = reader.owner(owner.relative_to(self.root).as_posix()) if reader is not self else (
                xml(owner) if owner.is_file() else None)
            if owner_xml is not None and preview is not None:
                preview["owner"] = ET.tostring(owner_xml, encoding="unicode")
            if owner_xml is not None and not first_view:
                type_sources.append(owner_xml)
                props=owner_xml.find('*/Properties')
                if props is not None:
                    # 对象表格列的精度保存在所属对象的表格部分，路径前缀来自表单主属性。
                    owner_type = f"cfg:{owner_xml[0].tag}Object.{props.findtext('Name', '')}"
                    if main_type == owner_type:
                        layout['hasDefaultList'] = (bool(props.findtext('DefaultListForm', '').strip()) and
                                                    props.findtext('UseStandardCommands') != 'false')
                        for section in owner_xml.findall('*/ChildObjects/TabularSection'):
                            prefix = main_name + '.' + section.findtext('Properties/Name', '') + '.'
                            for column in section.findall('ChildObjects/Attribute/Properties'):
                                key = prefix + column.findtext('Name', '')
                                if key in bindings:
                                    column_type(key, column)
                    if reader is not self:
                        layout["posting"] = props.findtext("Posting") == "Allow"
                        layout["defaultObjectForm"] = props.findtext("DefaultObjectForm") == (
                            owner_xml[0].tag + "." + props.findtext("Name", "") + ".Form." + Path(rel).parents[1].name)
                    layout['autoNumber'] = props.findtext('Autonumbering') == 'true'
                    layout['standard']={a.get('name'):dict(synonym=localized(a,'Synonym'),
                        required=a.findtext('FillChecking')=='ShowError', length=props.findtext(a.get('name')+'Length','0'))
                        for a in props.findall('StandardAttributes/StandardAttribute') if a.get('name') in
                        ('Code','Number','Description','Date','Parent','Owner','Ref','DeletionMark','Posted')}
                    if owner_xml[0].tag == 'Document':
                        standard = layout['standard']
                        standard.setdefault('Date', {})['dataType'] = TYPE_NAMES['DateTime']
                        number = standard.setdefault('Number', {})
                        number['length'] = props.findtext('NumberLength', '0')
        if first_view:
            layout["parts"] = parts
            return layout
        layout['numericTypes'] = sorted(TYPE_NAMES['DefinedType'] + '.' + t.split('.', 1)[1]
                                  for t in {e.text for src in type_sources for e in src.iter('TypeSet')}
                                  if t and t.startswith('cfg:DefinedType.') and base_types(t) == {'xs:decimal'})
        layout['interface']=[dict(panel=panel.tag,command=item.findtext('Command',''),
                                  index=item.findtext('Index',''),visible=item.findtext('Visible/Common',item.findtext('DefaultVisible','')))
                             for panel in root.findall('CommandInterface/*') for item in panel.findall('Item')]
        layout['always']=[a.text for a in root.findall('Attributes/Attribute/UseAlways/Field') if a.text]
        return layout
