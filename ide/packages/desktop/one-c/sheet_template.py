"""Bounded MCP views and edits for the IDE spreadsheet document."""
from collections import defaultdict

import creation
import spreadsheet


class Template:
    def __init__(self, dump, rel):
        base, suffix, file = rel.rpartition('/Ext/')
        parts = base.split('/')
        common = len(parts) == 2 and parts[0] == 'CommonTemplates'
        nested = len(parts) >= 4 and parts[-2] == 'Templates'
        if dump.external or not (common or nested) or not suffix or file != 'Template.xml':
            raise ValueError('Выберите общий или вложенный макет табличного документа')
        descriptor = base + '.xml'
        self.owner = dump.path(descriptor)
        if self.owner != dump.root / descriptor:
            raise ValueError('Недопустимый путь описания макета')
        creation.owner_chain(dump, descriptor)
        self.source = self.owner.read_bytes()
        obj = creation.xml(self.source)[0]
        if obj.tag != ('CommonTemplate' if common else 'Template') or obj.findtext('Properties/Name') != parts[-1]:
            raise ValueError('Не найдено описание макета')
        kind = obj.findtext('Properties/TemplateType')
        if kind == 'DataCompositionSchema':
            raise ValueError('Это схема компоновки данных. Используйте read_dcs или edit_dcs')
        if kind != 'SpreadsheetDocument':
            raise ValueError('Поддерживается только макет типа SpreadsheetDocument')


def keys(data, required, optional=()):
    if not isinstance(data, dict) or not required <= data.keys() or data.keys() - required - set(optional):
        raise ValueError('Неверный состав свойств табличного макета')


def read(dump, body, revision):
    keys(body, {'path'}, ('range', 'areaOffset', 'areaLimit', 'textLimit'))
    window = body.get('range', dict(row=1, column=1, endRow=10, endColumn=10))
    keys(window, {'row', 'column', 'endRow', 'endColumn'})
    r = spreadsheet.bounded(window['row'], 1, spreadsheet.MAX_ROWS)
    c = spreadsheet.bounded(window['column'], 1, spreadsheet.MAX_COLUMNS)
    end = spreadsheet.bounded(window['endRow'], r, spreadsheet.MAX_ROWS)
    right = spreadsheet.bounded(window['endColumn'], c, spreadsheet.MAX_COLUMNS)
    count = (end - r + 1) * (right - c + 1)
    length = spreadsheet.bounded(body.get('textLimit', 1024), 1, 65535)
    if count > 256 or count * length > 256 * 1024:
        raise ValueError('Сузьте диапазон чтения ячеек или уменьшите textLimit')
    offset = spreadsheet.bounded(body.get('areaOffset', 0), 0, 2**31 - 1)
    limit = spreadsheet.bounded(body.get('areaLimit', 50), 1, 100)
    last = offset + limit

    rel = body['path']
    Template(dump, rel)
    raw = dump.path(rel).read_bytes()
    support, _ = dump.permission(rel, raw)
    sheet = spreadsheet.project(raw)
    areas = sheet['areas']
    rows, cells = [], []
    for y in range(r - 1, end):
        row = sheet['rows'].get(y, {})
        grid_id = row.get('grid', '')
        grid = sheet['grids'].get(grid_id, sheet['grids'][''])
        rows.append(dict(row=y + 1, grid=grid_id, columns=grid['size'], editableColumns=grid['viewSize']))
        for x in range(c - 1, right):
            cell = row.get('cells', {}).get(x)
            if cell is not None:
                cells.append(cell_view(sheet, grid, row, cell, y, x, length))
    return dict(revision=revision(raw), editable=bool(support and sheet['writable']), support=support,
                height=sheet['height'], editableRows=sheet['viewHeight'], range=window, rows=rows, cells=cells,
                areas=dict(total=len(areas), nextOffset=last if last < len(areas) else None,
                           items=[area_view(area) for area in areas[offset:last]]))


def cell_view(sheet, grid, row, cell, y, x, length):
    number_format = ''
    formats = sheet['formats']
    for index in (sheet['default'], grid.get('f', 0), grid['cols'].get(x, 0), row.get('f', 0), cell['f']):
        if 0 <= index < len(formats):
            number_format = formats[index].get('format', number_format)
    result = dict(row=y + 1, column=x + 1, type=cell['type'], readOnly=cell['special'])
    for field, value, limit in (('value', cell['value'], length), ('numberFormat', number_format, 1024)):
        result[field] = value[:limit]
        if len(value) > limit:
            result[field + 'Length'] = len(value)
    return result


def area_view(area):
    item = dict(name=area['name'], type=area['type'], grid=area['grid'])
    if area['r'] >= 0:
        item.update(row=area['r'] + 1, endRow=area['end'] + 1)
    if area['c'] >= 0:
        item.update(column=area['c'] + 1, endColumn=area['right'] + 1)
    return item


def identifier(value):
    text = spreadsheet.verify_text(value)
    if not 1 <= len(text) <= 128:
        raise ValueError('Укажите имя длиной от 1 до 128 символов')
    return text


def cell_edit(op):
    keys(op, {'op', 'row', 'column'}, ('type', 'value', 'numberFormat'))
    r = spreadsheet.bounded(op['row'], 1, spreadsheet.MAX_ROWS) - 1
    c = spreadsheet.bounded(op['column'], 1, spreadsheet.MAX_COLUMNS) - 1
    change = {k: op[k] for k in ('type', 'value', 'numberFormat') if k in op}
    if not change:
        raise ValueError('Укажите содержимое ячейки или numberFormat')
    if ('type' in change) != ('value' in change):
        raise ValueError('Передайте type и value вместе')
    if 'value' in change:
        spreadsheet.verify_text(change['value'])
    return f'{r}:{c}', change


def area_add(op):
    keys(op, {'op', 'name'}, ('row', 'endRow', 'column', 'endColumn', 'grid'))
    change = dict(name=identifier(op['name']), grid=op.get('grid', ''))
    for start, end, first, last, maximum in (('row', 'endRow', 'r', 'end', spreadsheet.MAX_ROWS),
                                             ('column', 'endColumn', 'c', 'right', spreadsheet.MAX_COLUMNS)):
        if start in op or end in op:
            low = spreadsheet.bounded(op.get(start), 1, maximum)
            high = spreadsheet.bounded(op.get(end, low), low, maximum)
            change.update({first: low - 1, last: high - 1})
        else:
            change.update({first: -1, last: -1})
    return change


def changes(sheet, operations):
    if not isinstance(operations, list) or not 1 <= len(operations) <= 100:
        raise ValueError('Передайте от 1 до 100 операций над макетом')
    areas = defaultdict(list)
    for area in sheet['areas']:
        areas[area['name'].casefold()].append(area['index'])
    result = {}
    for i, op in enumerate(operations):
        kind = op.get('op') if isinstance(op, dict) else None
        if kind == 'setCell':
            key, change = cell_edit(op)
        elif kind == 'addArea':
            key, change = f'area:new{i}', area_add(op)
        elif kind in ('renameArea', 'removeArea'):
            keys(op, {'op', 'name', 'newName'} if kind == 'renameArea' else {'op', 'name'})
            name = identifier(op['name'])
            indices = areas.get(name.casefold(), [])
            if len(indices) != 1:
                raise ValueError(f'Нужна одна существующая именованная область: {name}')
            key = f'area:{indices[0]}'
            change = dict(name=identifier(op['newName'])) if kind == 'renameArea' else dict(remove=True)
        else:
            raise ValueError('Неизвестная операция с табличным макетом')
        if key in result:
            raise ValueError(f'Повторная операция с ячейкой или областью: {i + 1}')
        result[key] = change
    return result


def patch(raw, operations, dump=None):
    updated = spreadsheet.patch(raw, changes(spreadsheet.project(raw), operations), dump, expand=True)
    spreadsheet.project(updated)
    return updated
