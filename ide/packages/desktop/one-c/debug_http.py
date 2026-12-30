"""The XML protocol of the 1C HTTP debug server."""

from language import tr
from debug_external import ExternalModule
import base64
import xml.etree.ElementTree as ET
from http.client import HTTPConnection, HTTPException, HTTPSConnection
from time import monotonic
from urllib.parse import urlsplit
from uuid import uuid4

ROOT = "http://v8.1c.ru/8.3/debugger/debug"
NS = {
    "": "RDBGRequestResponse",
    "d": "BaseData",
    "bp": "Breakpoints",
    "c": "Calculations",
    "a": "AutoAttach",
    "r": "RTEFilter",
}
ZERO = "00000000-0000-0000-0000-000000000000"
COLLECTION_PAGE = 50


def add(node, key, value=None, kind=None):
    child = ET.SubElement(node, key, {"xsi:type": kind} if kind else {})
    if value is not None:
        child.text = str(value).lower() if isinstance(value, bool) else str(value)
    return child


def decode(text):
    return base64.b64decode(text or "").decode("utf-8", errors="replace")


def value(name, node):
    if node is None:
        return {"name": name, "value": tr("Нет значения"), "type": ""}
    kind = node.findtext("typeName", "")
    rendered = node.findtext("pres")
    indexed = node.findtext("isIIndexedCollectionRO") == "true"
    enumerable = node.findtext("isSupportIEnumValue") == "true"
    return {
        "name": name,
        "type": kind,
        "value": decode(rendered) if rendered is not None else node.findtext("valueDecimal", kind),
        "expandable": node.findtext("isExpandable") == "true",
        "collection": "collection" if indexed else "enum" if enumerable else "",
    }


def target_ref(node, key, uid):
    add(add(node, key, kind="d:DebugTargetIdLight"), "d:id", uid)


def calculation(node, key, frame, expression, path, ticket, view, offset=0):
    expr = add(node, key, kind="c:CalculationSourceDataStorage")
    add(expr, "c:stackLevel", frame)
    source = add(expr, "c:srcCalcInfo")
    add(source, "c:expressionResultID", ticket)
    if expression is not None:
        item = add(source, "c:calcItem")
        add(item, "c:itemType", "expression")
        add(item, "c:expression", expression)
        add(item, "c:property", "")
    for segment in path:
        item = add(source, "c:calcItem")
        if type(segment) is int:
            add(item, "c:itemType", "index")
            add(item, "c:index", segment)
        else:
            add(item, "c:itemType", "property")
            add(item, "c:property", segment)
    add(source, "c:interfaces", view)
    if view in ("collection", "enum"):
        add(source, "c:startIndex", offset)
        add(source, "c:pageSize", COLLECTION_PAGE)
    options = add(expr, "c:presOptions")
    add(options, "c:maxTextSize", 16384)
    add(options, "c:stopOnFirstEOL", False)


class DebugHTTP:
    def __init__(self, address, alias):
        self.address = address
        self.alias = alias
        self.uid = str(uuid4())
        self.deadline = None  # The time by which the end of the session has to be over.
        endpoint = urlsplit(address)
        self.connection = HTTPSConnection if endpoint.scheme == "https" else HTTPConnection
        self.host, self.port = endpoint.hostname, endpoint.port
        if not self.port:
            raise ValueError(tr("Укажите порт сервера отладки"))

    def request(self):
        node = ET.Element("request", {"xmlns:xsi": "http://www.w3.org/2001/XMLSchema-instance"})
        for prefix, name in NS.items():
            node.set("xmlns:" + prefix if prefix else "xmlns", ROOT + name)
        add(node, "infoBaseAlias", self.alias)
        add(node, "idOfDebuggerUI", self.uid)
        return node

    def send(self, command, node=None):
        ping = command == "pingDebugUIParams"
        path = "/e1crdbg/rdbg?cmd=" + command + ("&dbgui=" + self.uid if ping else "")
        data = ET.tostring(self.request() if node is None else node, encoding="utf-8")
        timeout = 15 if ping else 8
        if self.deadline is not None:
            timeout = min(timeout, max(0.1, self.deadline - monotonic()))
        client = self.connection(self.host, self.port, timeout=timeout)
        try:
            client.request(
                "POST", path, data, {"Content-Type": "application/xml; charset=utf-8", "User-Agent": "1CV8"}
            )
            reply = client.getresponse()
            raw = reply.read(64 * 1024 * 1024 + 1)
            if len(raw) > 64 * 1024 * 1024:
                raise ValueError(tr.shared("Ответ отладчика превышает 64 МБ"))
            if b"<!DOCTYPE" in raw:
                raise ValueError(tr.shared("Недопустимый XML отладчика"))
            root = ET.fromstring(raw) if raw.strip() else ET.Element("response")
            for element in root.iter():
                element.tag = element.tag.rpartition("}")[2]
            if reply.status not in (200, 204) or root.tag != "response":
                detail = root.findtext(".//descr")
                raise ValueError(tr.shared("{command} · HTTP {status} · {detail}", {
                    "command": command, "status": reply.status,
                    "detail": detail[:500] if detail is not None else tr.shared("Ошибка сервера отладки")}))
            return root
        except (HTTPException, OSError, ET.ParseError) as exc:
            raise ValueError(tr.shared("Нет ответа сервера отладки 1С ({command}) · {exc}", {'command': format(command), 'exc': format(exc)})) from exc
        finally:
            client.close()

    def attach(self, password):
        node = self.request()
        if password:
            add(node, "credentials", password)
        add(add(node, "options"), "foregroundAbility", False)
        result = self.send("attachDebugUI", node).findtext("result")
        if result != "registered":
            raise ValueError(tr.shared("Сервер отладки отклонил подключение ({result}). Проверьте псевдоним и пароль.", {'result': format(result)}))

    def initial(self):
        node = self.request()
        add(add(node, "data"), "breakOnNextLine", False)
        self.send("initSettings", node)

    def auto(self, types):
        node = self.request()
        settings = add(node, "autoAttachSettings")
        for kind in types:
            add(settings, "a:targetType", kind)
        add(settings, "a:areaName", "")
        self.send("setAutoAttachSettings", node)

    def connect_targets(self, ids, attach):
        if not ids:
            return
        node = self.request()
        add(node, "attach", attach)
        for uid in ids:
            target_ref(node, "id", uid)
        return self.send("attachDetachDbgTargets", node)

    def errors(self, stop, filters):
        node = self.request()
        state = add(node, "state")
        add(state, "r:stopOnErrors", stop)
        add(state, "r:analyzeErrorStr", bool(filters))
        for message in filters:
            item = add(state, "r:strTemplate")
            add(item, "r:include", True)
            add(item, "r:str", message)
        self.send("setBreakOnRTE", node)

    def breakpoints(self, groups):
        node = self.request()
        workspace = add(node, "bpWorkspace")
        for identity, points in groups.items():
            group = add(workspace, "bp:moduleBPInfo")
            module = add(group, "bp:id")
            if isinstance(identity, ExternalModule):
                for name, value in identity.fields():
                    add(module, "d:" + name, value)
            else:
                ext, obj, prop = identity
                add(module, "d:type", "ExtensionModule" if ext else "ConfigModule")
                add(module, "d:URL", "")
                add(module, "d:extensionName", ext)
                add(module, "d:objectID", obj)
                add(module, "d:propertyID", prop)
                add(module, "d:extId", 0)
            for line, condition in points:
                point = add(group, "bp:bpInfo")
                for field, val in {
                    "line": line,
                    "isActive": True,
                    "breakOnCondition": bool(condition),
                    "condition": condition,
                    "breakOnParentMethod": False,
                    "parentMethod": "",
                    "breakOnHitCount": False,
                    "hitCountVariant": 0,
                    "hitCount": 1,
                    "temp": condition is None,
                }.items():
                    add(point, "bp:" + field, val)
        self.send("setBreakpoints", node)

    def measure(self, uid):
        node = self.request()
        add(node, "measureModeSeanceID", uid or ZERO)
        self.send("setMeasureMode", node)

    def step(self, target, action):
        node = self.request()
        target_ref(node, "targetID", target)
        add(node, "action", action)
        add(node, "simple", False)
        self.send("step", node)

    def halted(self):
        """The targets that wait for a command of the debugger."""
        rows = self.send("getDbgAllTargetStates").findall("item")
        return {row.findtext("targetID/id") for row in rows if row.findtext("state") in ("StopOnNextLine", "Evaluating")}

    def evaluate(self, target, frame, expression, path, ticket, view, offset):
        node = self.request()
        add(node, "calcWaitingTime", 150)
        target_ref(node, "targetID", target)
        calculation(node, "expr", frame, expression, path, ticket, view, offset)
        return self.send("evalExpr" if expression is not None else "evalLocalVariables", node).find("result")

    def modify(self, target, frame, expression, path, new_expression):
        node = self.request()
        target_ref(node, "targetID", target)
        calculation(node, "modifyDataPath", frame, expression, path, str(uuid4()), "none")
        new = add(node, "newValueInfo")
        add(new, "c:variant", "expr")
        add(new, "c:valueExpression", new_expression)
        add(node, "timeout", 5000)
        response = self.send("modifyValue", node)
        result = response.find("newValueState")
        if result is not None and result.findtext("evalResultState") == "correctly":
            return
        error = decode(response.findtext("errorDescr"))
        if result is not None:
            error = decode(result.findtext("exceptionStr")) or error
        raise ValueError(error or tr("1С не установила новое значение"))


def properties(node, path):
    if node is None:
        return []
    rows = []
    for item in node.findall("valueOfContextPropInfo"):
        name = item.findtext("propInfo/propName")
        if name is None:
            continue
        row = value(name, item.find("valueInfo"))
        if error := decode(item.findtext("propInfo/errorStr")):
            row.update(type="Ошибка", value=error)
        row.update(path=[*path, name], writable=item.findtext("propInfo/isWritable") != "false")
        rows.append(row)
    return rows


def values(result, expression, path, view, offset):
    if result.findtext("evalResultState") != "correctly":
        message = decode(result.findtext("exceptionStr")) or tr("Не удалось вычислить значение")
        if expression is None or (view == "none" and not path):
            return {"values": [{"name": expression or tr("Переменные"), "type": "Ошибка", "value": message}]}
        raise ValueError(message)
    data = result.find("calculationResult")
    info = result.find("resultValueInfo")
    if view == "context":
        return {"values": properties(data, path), "type": info.findtext("typeName", "") if info is not None else ""}
    if view == "none":
        return {"values": [dict(value(path[-1] if path else expression, info), path=path)]}
    if info is None or info.findtext("collectionSize") is None:
        raise ValueError(tr("1С не вернула размер коллекции"))
    count = int(info.findtext("collectionSize"))
    field = "valueOfCollectionInfo" if view == "collection" else "valueOfEnumInfo"
    items = [] if data is None else data.findall(field)
    rows = [
        dict(value(index, item.find("valueInfo")), fields=properties(item, []))
        for index, item in enumerate(items, offset)
    ]
    return {"count": count, "values": rows}
