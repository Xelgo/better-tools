"""Rules for registering the first composition schema in an external report."""

from language import tr
from metadata import validate_name, xml
from properties import _spans


PROPERTY = 'MainDataCompositionSchema'


def request(dump, body):
    if not dump.external or body.get('path') != dump.external:
        raise ValueError(tr('Выберите описание внешнего отчёта'))
    if set(body) != {'path', 'revision', 'name', 'externalMainDcs'} or body['externalMainDcs'] is not True:
        raise ValueError(tr('Нужны имя макета и ревизия внешнего отчёта'))
    return dict(body, kind='Template', templateType='DataCompositionSchema')


def validate(dump, report):
    props = report.find('Properties')
    if report.tag != 'ExternalReport' or props is None or report.find('ChildObjects') is None:
        raise ValueError(tr('Основную СКД можно создать только во внешнем отчёте'))
    name = validate_name(props.findtext('Name'))
    if dump.external != name + '.xml':
        raise ValueError(tr('Имя внешнего отчёта не соответствует файлу'))
    main = props.findall(PROPERTY)
    if len(main) > 1 or any((node.text or '').strip() or len(node) for node in main):
        raise ValueError(tr('У отчёта уже назначена основная СКД'))
    for template in report.findall('ChildObjects/Template'):
        rel = f'{name}/Templates/{validate_name(template.text)}.xml'
        path = dump.path(rel)
        if path != dump.root / rel or not path.is_file():
            raise ValueError(tr('Не найдено описание зарегистрированного макета: {name}', {'name': template.text}))
        if xml(path)[0].findtext('Properties/TemplateType') == 'DataCompositionSchema':
            raise ValueError(tr('В отчёте уже есть макет СКД'))
    return (name,)


def assign(raw, report, name, template, insert):
    props = report.find('Properties')
    ref = '0.0.' + str(list(report).index(props))
    value = f'<{PROPERTY}>ExternalReport.{name}.Template.{template}</{PROPERTY}>'
    main = props.find(PROPERTY)
    if main is None:
        return insert(raw, ref, value, container='Properties')
    ref += '.' + str(list(props).index(main))
    start, end = _spans(raw, {ref}, whole=True)[ref]
    return raw[:start] + value.encode() + raw[end:]
