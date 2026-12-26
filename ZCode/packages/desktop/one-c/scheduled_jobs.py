"""Read and publish the Designer JobSchedule companion of a ScheduledJob."""
from language import tr
from datetime import date, time
from hashlib import sha256
import re
from types import SimpleNamespace
from xml.dom import minidom
from xml.parsers.expat import ExpatError

import creation
from metadata import xml
from storage import checked

DATES = ("BeginDate", "EndDate")
TIMES = ("BeginTime", "EndTime", "CompletionTime")
SECONDS = ("CompletionInterval", "RepeatPeriodInDay", "RepeatPause")
NUMBERS = (*SECONDS, "WeekDayInMonth", "DayInMonth", "WeeksPeriod", "DaysRepeatPeriod")
MASKS = {"WeekDays": 7, "Months": 12}
DETAIL = "DetailedDailySchedules"
ENTERPRISE = "http://v8.1c.ru/8.1/data/enterprise"
EMPTY_DATE, EMPTY_TIME = "0001-01-01", "00:00:00"


def matches(rel):
    return re.fullmatch(r"ScheduledJobs/\w+\.xml", rel)


def resource(dump, rel):
    path = checked((dump.root / rel).with_suffix("") / "Ext" / "Schedule.xml")
    if not path.exists():
        return path, None
    if not path.is_file() or path.stat().st_nlink != 1:
        raise ValueError(tr("Расписание должно быть обычным файлом"))
    return path, path.read_bytes()


def children(node, tag):
    return [c for c in node.childNodes if c.nodeType == c.ELEMENT_NODE and c.localName == tag]


def parse(raw, version):
    if raw is None:
        if not re.fullmatch(r"\d+\.\d+", version):
            raise ValueError(tr("Неизвестная версия XML"))
        raw = (f'<JobSchedule xmlns="http://v8.1c.ru/8.3/xcf/extrnprops" xmlns:ent="{ENTERPRISE}" '
               f'version="{version}">\n\t<Schedule WeeksPeriod="1" DaysRepeatPeriod="1">'
               '\n\t\t<ent:WeekDays>1 2 3 4 5 6 7</ent:WeekDays>'
               '\n\t\t<ent:Months>1 2 3 4 5 6 7 8 9 10 11 12</ent:Months>\n\t</Schedule>\n</JobSchedule>').encode()
    if b"<!DOCTYPE" in raw or b"\0" in raw:
        raise ValueError(tr("Требуется XML расписания в UTF-8 без DTD"))
    doc = minidom.parseString(raw)
    root = doc.documentElement
    if root.localName != "JobSchedule" or len(children(root, "Schedule")) != 1:
        raise ValueError(tr("Неверный формат Schedule.xml"))
    return children(root, "Schedule")[0]


def decode(node, detail=False):
    result = {}
    for key in TIMES if detail else (*DATES, *TIMES):
        value = node.getAttribute(key)
        result[key] = "" if value == (EMPTY_DATE if key in DATES else EMPTY_TIME) else value
    for key in SECONDS if detail else NUMBERS:
        result[key] = int(node.getAttribute(key) or 0)
    if not detail:
        for key in MASKS:
            elements = children(node, key)
            if len(elements) > 1:
                raise ValueError(tr("Повторяющийся элемент {key}", {'key': key}))
            text = "".join(c.data for e in elements for c in e.childNodes if c.nodeType in (c.TEXT_NODE, c.CDATA_SECTION_NODE))
            result[key] = sorted(int(v) for v in text.split())
        result[DETAIL] = [dict(decode(item, True), index=i) for i, item in enumerate(children(node, DETAIL))]
    return result


def validate(value, detail=False):
    keys = {*TIMES, *SECONDS, "index"} if detail else {*DATES, *TIMES, *NUMBERS, *MASKS, DETAIL}
    if not isinstance(value, dict) or value.keys() != keys:
        raise ValueError(tr("Проверьте состав полей расписания"))
    for key in TIMES if detail else (*DATES, *TIMES):
        text = value[key]
        pattern = r"\d{4}-\d\d-\d\d" if key in DATES else r"\d\d:\d\d:\d\d"
        if not isinstance(text, str) or text and not re.fullmatch(pattern, text):
            raise ValueError(tr("Проверьте дату и время"))
        if text:
            (date if key in DATES else time).fromisoformat(text)
    for key in SECONDS if detail else NUMBERS:
        number = value[key]
        limit = {"WeekDayInMonth": 5, "DayInMonth": 31}.get(key)
        low, high = (-limit, limit) if limit else (0, 2147483647)
        if type(number) is not int or not low <= number <= high:
            raise ValueError(tr("{key} вне диапазона {low}…{high}", {'key': format(key), 'low': format(low), 'high': format(high)}))
    if detail:
        return
    if value["EndDate"] and value["BeginDate"] > value["EndDate"]:
        raise ValueError(tr("Дата окончания раньше даты начала"))
    for key, maximum in MASKS.items():
        items = value[key]
        if (not isinstance(items, list) or any(type(n) is not int or not 1 <= n <= maximum for n in items)
                or items != sorted(set(items))):
            raise ValueError(tr("Проверьте дни недели и месяцы"))
    if not isinstance(value[DETAIL], list):
        raise ValueError(tr("Проверьте детальное расписание дня"))
    for item in value[DETAIL]:
        validate(item, True)


def model(raw):
    value = decode(parse(raw, "2.20"))
    validate(value)
    return dict(revision=sha256(raw).hexdigest() if raw is not None else None, value=value)


def read(dump, rel):
    try:
        return model(resource(dump, rel)[1])
    except (OSError, ValueError, ExpatError) as exc:
        return dict(error=tr("Не удалось прочитать расписание. {exc}", {'exc': format(exc)}))


def append(node, key, indent):
    doc = node.ownerDocument
    item = doc.createElementNS(ENTERPRISE, "ent:" + key)
    last = node.lastChild
    before = last if last and last.nodeType == last.TEXT_NODE and not last.data.strip() else None
    node.insertBefore(doc.createTextNode("\n" + "\t" * indent), before)
    node.insertBefore(item, before)
    return item


def encode(raw, version, value):
    validate(value)
    node = parse(raw, version)
    doc = node.ownerDocument
    if not doc.documentElement.hasAttribute("xmlns:ent"):
        doc.documentElement.setAttribute("xmlns:ent", ENTERPRISE)

    def attributes(element, fields, keys):
        for key in keys:
            default = EMPTY_DATE if key in DATES else EMPTY_TIME
            element.setAttribute(key, str(fields[key]) if fields[key] != "" else default)

    attributes(node, value, (*DATES, *TIMES, *NUMBERS))
    for key in MASKS:
        found = children(node, key)
        el = found[0] if found else append(node, key, 2)
        for child in list(el.childNodes):
            if child.nodeType in (child.TEXT_NODE, child.CDATA_SECTION_NODE):
                el.removeChild(child)
        if value[key]:
            el.appendChild(doc.createTextNode(" ".join(map(str, value[key]))))
    # Reuse existing interval elements so extensions and their calendar fields survive edits.
    original = children(node, DETAIL)
    for el in original:
        prev = el.previousSibling
        if prev and prev.nodeType == prev.TEXT_NODE and not prev.data.strip():
            node.removeChild(prev)
        node.removeChild(el)
    used = set()
    for fields in value[DETAIL]:
        i = fields["index"]
        el = append(node, DETAIL, 2)
        if i is None:
            attributes(el, dict(BeginDate="", EndDate="", WeekDayInMonth=0, DayInMonth=0,
                                WeeksPeriod=1, DaysRepeatPeriod=0), (*DATES, *NUMBERS[3:]))
            for key in MASKS:
                append(el, key, 3)
            el.appendChild(doc.createTextNode("\n\t\t"))
        else:
            if type(i) is not int or not 0 <= i < len(original) or i in used:
                raise ValueError(tr("Неверный номер интервала"))
            used.add(i)
            node.replaceChild(original[i], el)
            el = original[i]
        attributes(el, fields, (*TIMES, *SECONDS))
    text = '<?xml version="1.0" encoding="UTF-8"?>\n' + "".join(c.toxml() for c in doc.childNodes)
    if raw is None or b"\r\n" in raw:
        text = text.replace("\n", "\r\n")
    return text.encode("utf-8-sig" if raw is None or raw.startswith(b"\xef\xbb\xbf") else "utf-8")


def publication(dump, rel, raw, draft, conflict_type, message):
    name, = creation.owner_chain(dump, rel)
    root = xml(raw)
    if root[0].tag != "ScheduledJob" or root[0].findtext("Properties/Name") != name:
        raise ValueError(tr("Ожидалось регламентное задание"))
    path, before = resource(dump, rel)
    if not isinstance(draft, dict) or set(draft) != {"revision", "value"}:
        raise ValueError(tr("Неверные данные расписания"))
    if draft["revision"] != (sha256(before).hexdigest() if before is not None else None):
        raise conflict_type(message)
    after = encode(before, root.get("version", "2.20"), draft["value"])
    return model(after), (path, before, after)


def publish(dump, rel, raw, updated, draft, support, commit, conflict_type, message):
    result, (path, before, after) = publication(dump, rel, raw, draft, conflict_type, message)
    owner = checked(dump.root / rel)
    commit(dump, path, path, before, after, support, message, SimpleNamespace(owner=owner, source=raw), resolve=checked)
    try:
        if checked(owner).read_bytes() != raw or dump.support is not support or resource(dump, rel)[1] != after:
            raise conflict_type(message)
        commit(dump, rel, owner, raw, updated, support, message, SimpleNamespace(owner=path, source=after))
    except Exception:
        if checked(path).read_bytes() == after:
            if before is None:
                path.unlink()
            else:
                commit(dump, path, path, after, before, support, message, resolve=checked)
        raise
    return result
