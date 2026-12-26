"""Project Designer spreadsheet XML and patch only explicit edits to the selected revision."""
import re
import xml.etree.ElementTree as ET
from bisect import bisect_left, bisect_right
from collections import Counter
from xml.dom import minidom

from metadata import localized, object_path, xml
from properties import _spans

NS = 'http://v8.1c.ru/8.2/data/spreadsheet'
CORE = 'http://v8.1c.ru/8.1/data/core'
UI = 'http://v8.1c.ru/8.1/data/ui'
XSI = 'http://www.w3.org/2001/XMLSchema-instance'
SPARE = 2
MAX_ROWS, MAX_COLUMNS, MAX_CELLS = 100000, 16384, 180000
EDGES = 'leftBorder topBorder rightBorder bottomBorder'.split()
FIELDS = ['font', *EDGES, 'border'] + (
    'height borderColor width autoWidthCalculation widthWeightFactor horizontalAlignment verticalAlignment '
    'textColor backColor patternColor pattern textPlacement fillType protection hidden textOrientation detailsUse '
    'bySelectedColumns markNegatives containsValue valueType format controlType hyperLink autoMarkIncomplete '
    'indent autoIndent editFormat columnSizeChange mask picIndex pictureSizeMode picHorizontalAlignment '
    'picVerticalAlignment textPosition').split()
LINES = {key:dict(style=style,width=str(width)) for key,style,width in (
    ('thin','Solid',1), ('medium','Solid',2), ('thick','Solid',3), ('dotted','Dotted',1),
    ('dashed','ThinDashed',1), ('double','Double',1), ('none','None',1))}


def is_template(path):
    return path.name.lower() in ('template.xml','commontemplate.xml') and path.parent.name.lower()=='ext'


def integer(el, path, default=0):
    return int(el.findtext(path) or default)


def configuration_language(dump):
    dump = getattr(dump, 'sheet_configuration', dump)
    for source in (dump, getattr(dump, 'base_dump', None)):
        if not source or source.external:
            continue
        cfg = xml(source.path('Configuration.xml'))
        name = (cfg.findtext('Configuration/Properties/DefaultLanguage') or
                cfg.findtext('Configuration/ChildObjects/Language', '')).split('.')[-1]
        if name.isidentifier():
            path = source.path(object_path('Language', name))
            if path.is_file():
                code = xml(path).findtext('Language/Properties/LanguageCode')
                if code:
                    return code, name
    return 'ru', 'Русский'


def language_settings(dump, doc=None):
    code, name = configuration_language(dump)
    settings = (doc or minidom.Document()).createElement('languageSettings')
    put(settings, 'currentLanguage', code)
    put(settings, 'defaultLanguage', code)
    info = ensure(settings, 'languageInfo')
    put(info, 'id', code)
    put(info, 'code', name)
    put(info, 'description', name)
    return settings


def project(raw):
    if b'<!DOCTYPE' in raw or b'\0' in raw or NS.encode() not in raw[:4096]:
        raise ValueError('Ожидался макет табличного документа')
    root = xml(raw)
    if root.tag != 'document':
        raise ValueError('Ожидался табличный документ')
    language = root.findtext('languageSettings/currentLanguage') or root.findtext('languageSettings/defaultLanguage')
    formats = [{}] + [{e.tag:e.text for e in f if e.text} for f in root.findall('format')]
    fonts = [f.attrib for f in root.findall('font')]
    lines = [dict(style=e.findtext('style','Solid'), width=e.get('width','1')) for e in root.findall('line')]
    default = integer(root,'defaultFormatIndex')
    grids = {}
    for node in root.findall('columns'):
        cols = {integer(c,'index'):integer(c,'column/formatIndex') for c in node.findall('columnsItem')}
        size=integer(node,'size',max(cols,default=-1)+1)
        grids[node.findtext('id','')] = dict(cols=cols, size=size, declaredSize=size)
    grids.setdefault('',dict(cols={},size=0))
    rows = {}
    for item in root.findall('rowsItem'):
        row = item.find('row')
        if row is None:
            continue
        gid = row.findtext('columnsID','')
        grid = grids.get(gid,grids[''])
        cells = {}
        col = -1
        rf = integer(row,'formatIndex')
        for entry in row.findall('c'):
            col = integer(entry,'i',col+1)
            cell = entry.find('c')
            if cell is None:
                continue
            f = integer(cell,'f')
            kind = 'Parameter' if cell.find('parameter') is not None else 'Text'
            for idx in (default, grid['cols'].get(col,0),rf,f):
                if 0 < idx < len(formats):
                    kind = formats[idx].get('fillType',kind)
            value = cell.findtext('parameter','') if kind=='Parameter' else localized(cell,'tl',language or 'ru')
            special = cell.find('v') is not None or cell.find('pictureParameter') is not None
            if special and not value:
                value = cell.findtext('v') or cell.findtext('pictureParameter','')
            cells[col] = dict(f=f, type=kind, value=value or '', detail=cell.findtext('detailParameter',''), special=special)
        grid['size'] = max(grid['size'],col+1)
        start=integer(item,'index')
        end=integer(item,'indexTo',start)
        if not 0<=start<=end<MAX_ROWS:
            raise ValueError('Недопустимый диапазон строк макета')
        for r in range(start,end+1):
            if r in rows:
                raise ValueError('Диапазоны строк макета пересекаются')
            rows[r]=dict(grid=gid, f=rf, cells=cells)
    merges = []
    for node in root.findall('merge'):
        m = {k:integer(node,k) for k in ('r','c','w','h')}
        if m['r']==-1:
            m['grid']=node.findtext('columnsID','')
        merges.append(m)
        grid = grids.get(m.get('grid',rows.get(m['r'],{}).get('grid','')),grids[''])
        grid['size'] = max(grid['size'],m['c']+m['w']+1)
    areas, other_names = [], []
    for i, node in enumerate(root.findall('namedItem')):
        a = node.find('area')
        if a is not None:
            areas.append(dict(index=i,name=node.findtext('name',''),type=a.findtext('type',''),grid=a.findtext('columnsID',''),
                r=integer(a,'beginRow',-1), end=integer(a,'endRow',-1),
                c=integer(a,'beginColumn',-1), right=integer(a,'endColumn',-1)))
        else:
            other_names.append(node.findtext('name',''))
    height = max(1,integer(root,'height'),max(rows,default=0)+1,
                 max((m['r']+m['h']+1 for m in merges),default=0))
    if height>MAX_ROWS or any(g['size']>MAX_COLUMNS for g in grids.values()):
        raise ValueError('Размер листа превышает возможности редактора')
    # 工作区留白不属于 XML 尺寸，接近渲染上限时先保留原表格。
    used=sum(max(1,grids.get(rec['grid'],grids[''])['size']) for rec in rows.values())
    default_width=max(1,grids['']['size'])
    remaining=max(0,MAX_CELLS-used-(height-len(rows))*default_width)
    extra_rows=min(SPARE,MAX_ROWS-height,remaining//default_width)
    view_height=height+extra_rows
    extra_cols=min(SPARE,(remaining-extra_rows*default_width)//view_height)
    for g in grids.values():
        g['viewSize']=min(MAX_COLUMNS,max(1,g['size'])+extra_cols)
    writable=(bool(re.search(rb'<document[\s>]',raw[:4096]))
              and all(rec['grid'] in grids for rec in rows.values()))
    return dict(rows=rows,grids=grids,formats=formats,fonts=fonts,lines=lines,default=default,writable=writable,
                lineKinds=LINES,otherNames=other_names,language=language,
                height=height,viewHeight=view_height,merges=merges,areas=areas,drawings=len(root.findall('drawing')))


def children(parent, name=None):
    return [n for n in parent.childNodes if n.nodeType==n.ELEMENT_NODE and (not name or n.localName==name)]


def first(parent, name):
    return next(iter(children(parent,name)),None)


def value(parent, name, fallback=''):
    node=first(parent,name)
    return ''.join(n.data for n in node.childNodes if n.nodeType in (3,4)) if node else fallback


def ensure(parent, tag, before=()):
    node=first(parent,tag.split(':')[-1])
    if node is None:
        node=parent.ownerDocument.createElement(tag)
        anchor=next((n for n in children(parent) if n.localName in before),None)
        parent.insertBefore(node,anchor)
    return node


def put(parent, tag, text, before=()):
    node=ensure(parent,tag,before)
    for old in list(node.childNodes):
        node.removeChild(old)
    node.appendChild(node.ownerDocument.createTextNode(str(text)))
    return node


def remove(parent, name):
    node=first(parent,name)
    if node:
        parent.removeChild(node)


def bounded(v, low, high):
    if type(v) is not int or not low<=v<=high:
        raise ValueError('Число вне допустимого диапазона')
    return v


def verify_text(v):
    if not isinstance(v,str) or len(v)>65535 or re.search(r'[\x00-\x08\x0b\x0c\x0e-\x1f]',v):
        raise ValueError('Недопустимое содержимое ячейки')
    return v


def format_key(node):
    return tuple(node.attributes.items()), tuple(el.toxml() for el in children(node))


def indent_record(node, depth=1):
    """Designer indents element-only records with tabs. Leave scalar and mixed content alone."""
    if not children(node) or any(n.nodeType!=n.ELEMENT_NODE and
                                 (n.nodeType!=n.TEXT_NODE or n.data.strip()) for n in node.childNodes):
        return
    for n in list(node.childNodes):
        node.removeChild(n)
        if n.nodeType==n.ELEMENT_NODE:
            indent_record(n,depth+1)
            node.appendChild(node.ownerDocument.createTextNode('\n'+'\t'*(depth+1)))
            node.appendChild(n)
    node.appendChild(node.ownerDocument.createTextNode('\n'+'\t'*depth))


class SheetWriter:
    """Preserve the root and untouched XML records including prefix declarations and BOM."""
    def __init__(self, raw, doc):
        self.raw=raw
        self.sheet=project(raw)
        self.doc=doc
        self.root=doc.documentElement
        if self.root.namespaceURI!=NS or self.root.prefix or not self.sheet['writable']:
            raise ValueError('Запись этого варианта XML табличного документа не поддерживается')
        self.original=children(self.root)
        self.changed=set()
        self.removed=set()
        self.fonts=children(self.root,'font')
        self.formats=children(self.root,'format')
        self.format_ids={format_key(node):i for i,node in enumerate(self.formats,1)}
        self.lines=children(self.root,'line')
        self.grids={value(g,'id'):g for g in children(self.root,'columns')}
        self.rows={int(value(r,'index','0')):r for r in children(self.root,'rowsItem')}
        self.row_indices=sorted(self.rows)
        self.last_row=self.rows[self.row_indices[-1]] if self.rows else None
        self.column_merges=[m for m in self.sheet['merges'] if m['r']==-1]
        self.cells={}
        self.cache={}
        self.areas=children(self.root,'namedItem')

    def prepare_language(self, dump):
        self.language = self.sheet['language'] or '#'
        if first(self.root, 'languageSettings') is not None:
            return
        # A native sheet without languages uses "#". Older IDE sheets used "ru" even outside Russian projects.
        locales = self.root.getElementsByTagNameNS(CORE, 'lang')
        if any(el.firstChild and el.firstChild.data == '#' for el in locales):
            return
        self.settings = language_settings(dump, self.doc)
        self.language = value(self.settings, 'currentLanguage')

    def repair_language(self):
        self.add(self.settings)
        if self.language == 'ru':
            return
        for row in self.rows.values():
            for tl in row.getElementsByTagName('tl'):
                items = children(tl, 'item')
                if len(items) == 1 and value(items[0], 'lang') == 'ru':
                    put(items[0], 'v8:lang', self.language)
                    self.changed.add(row)

    def add(self, node, anchor=None):
        if anchor is None:
            sequence=('languageSettings columns rowsItem drawing templateMode defaultFormatIndex height vgRows '
                      'merge verticalUnmerge namedItem printSettings line font format picture').split()
            later=sequence[sequence.index(node.localName)+1:]
            anchor=next((el for el in children(self.root) if el.localName in later),None)
        self.root.insertBefore(node,anchor)
        self.changed.add(node)

    def typed(self, node, kind):
        for prefix,uri in [('xsi',XSI),('v8ui',UI)]:
            if prefix=='v8ui' and not kind.startswith('v8ui:'):
                continue
            if self.root.getAttribute('xmlns:'+prefix)!=uri:
                node.setAttribute('xmlns:'+prefix,uri)
        node.setAttribute('xsi:type',kind)

    def line(self, choice):
        if not isinstance(choice,str) or choice not in LINES:
            raise ValueError('Неизвестный вид линии')
        if choice in self.cache:
            return self.cache[choice]
        spec=LINES[choice]
        for i,node in enumerate(self.lines):
            style=first(node,'style')
            if (style and value(node,'style')==spec['style'] and node.getAttribute('gap') in ('','false')
                    and (node.getAttribute('width') or '1')==spec['width']
                    and style.getAttribute('xsi:type') in ('','v8ui:SpreadsheetDocumentCellLineType')):
                self.cache[choice]=i
                return i
        node=self.doc.createElement('line')
        node.setAttribute('width',spec['width'])
        node.setAttribute('gap','false')
        self.typed(put(node,'v8ui:style',spec['style']),'v8ui:SpreadsheetDocumentCellLineType')
        self.cache[choice]=len(self.lines)
        self.lines.append(node)
        self.add(node)
        return self.cache[choice]

    def borders(self, fmt, updates, inherited):
        if not isinstance(updates,dict) or not updates or updates.keys()-set(EDGES):
            raise ValueError('Неверные границы ячейки')
        old=self.sheet['formats'][fmt]
        edges={k:old.get(k,old.get('border')) for k in EDGES}
        before=edges.copy()
        for k,v in updates.items():
            if v=='none':
                ref=None
                for i in inherited:
                    layer=self.sheet['formats'][i]
                    ref=layer.get(k,layer.get('border',ref))
                if ref is None or self.sheet['lines'][int(ref)]['style']=='None':
                    edges[k]=None
                    continue
                if edges[k] is not None and self.sheet['lines'][int(edges[k])]['style']=='None':
                    continue
            edges[k]=str(self.line(v))
        if edges==before:
            return {}
        if len(set(edges.values()))==1:
            return {'border':edges['leftBorder']}
        return {k:v for k,v in edges.items() if v is not None}

    def style(self, parent, tag, updates, fmt=0, font=-1):
        """Copy-on-write for shared fonts and formats. Index zero means no explicit format."""
        props=updates.get('borders',{}).copy()
        for key, attr in [('align','horizontalAlignment'),('wrap','textPlacement'),('type','fillType'),
                          ('height','height'),('width','width')]:
            if key in updates:
                props[attr]=updates[key]
        attrs={k:updates[k] for k in ('bold','italic','underline','size') if k in updates}
        if not props and not attrs:
            return
        if attrs:
            fk=('font',font,tuple(sorted(attrs.items())))
            if fk not in self.cache:
                if 0<=font<len(self.fonts):
                    face=self.fonts[font].cloneNode(True)
                else:
                    face=self.doc.createElement('font')
                    for k,v in dict(faceName='Arial',height='8',kind='Absolute',scale='100').items():
                        face.setAttribute(k,v)
                for k,v in attrs.items():
                    face.setAttribute('height' if k=='size' else k,str(v).lower())
                self.cache[fk]=len(self.fonts)
                self.fonts.append(face)
                self.add(face)
            props['font']=self.cache[fk]
        key=('format',fmt,tuple(sorted(props.items())))
        if key not in self.cache:
            node=self.formats[fmt-1].cloneNode(True) if fmt else self.doc.createElement('format')
            if updates.get('borders'):
                for tag_name in [*EDGES,'border']:
                    remove(node,tag_name)
            for k,v in props.items():
                if v is not None:
                    put(node,k,v,FIELDS[FIELDS.index(k)+1:])
            signature=format_key(node)
            if not node.hasAttributes() and not children(node):
                self.format_ids[signature]=0
            if signature not in self.format_ids:
                self.formats.append(node)
                self.add(node)
                self.format_ids[signature]=len(self.formats)
            self.cache[key]=self.format_ids[signature]
        put(parent,tag,self.cache[key],('c','tl','v','parameter','detailParameter','pictureParameter'))

    def row(self, r):
        if r in self.sheet['rows']:
            i=bisect_right(self.row_indices,r)
            start=self.row_indices[i-1]
            item=self.rows[start]
            end=int(value(item,'indexTo',str(start)))
            if start!=end:
                # Keep the original node first so the other pieces follow it in the output.
                for a,b in ((start,r-1),(r,r),(r+1,end)):
                    if a>b:
                        continue
                    part=item if a==start else item.cloneNode(True)
                    if a!=start:
                        put(part,'index',a)
                        self.rows[a]=part
                        self.row_indices.insert(i,a)
                        i+=1
                    if a==b:
                        remove(part,'indexTo')
                    else:
                        put(part,'indexTo',b,('row',))
                    self.changed.add(part)
        elif r not in self.rows:
            item=self.doc.createElement('rowsItem')
            put(item,'index',r)
            if not self.rows:
                self.add(item)
                self.last_row=item
            self.rows[r]=item
        item=self.rows[r]
        self.changed.add(item)
        row=ensure(item,'row')
        remove(row,'empty')
        return row

    def columns(self, gid):
        if gid not in self.grids:
            node=self.doc.createElement('columns')
            if gid:
                put(node,'id',gid)
            put(node,'size',0)
            self.add(node)
            self.grids[gid]=node
        return self.grids[gid]

    def grow(self, height, widths):
        if height>self.sheet['height']:
            if first(self.root,'height') is None:
                self.add(self.doc.createElement('height'))
            self.changed.add(put(self.root,'height',height))
            if first(self.root,'vgRows') is not None:
                self.changed.add(put(self.root,'vgRows',height))
        for gid,size in widths.items():
            grid=self.sheet['grids'][gid]
            if size>grid.get('declaredSize',grid['size']):
                node=self.columns(gid)
                put(node,'size',size,('columnsItem',))
                self.changed.add(node)

    def cell(self, r, c, updates):
        if updates.keys()-{'type','value','align','wrap','detail','bold','italic','underline','size','borders'}:
            raise ValueError('Неизвестное свойство ячейки')
        for k,modes in [('type',('Text','Parameter','Template')),('align',('Left','Center','Right')),
                        ('wrap',('Wrap','Cut','Auto'))]:
            if k in updates and updates[k] not in modes:
                raise ValueError('Недопустимое свойство ячейки')
        for k in ('bold','italic','underline'):
            if k in updates and type(updates[k]) is not bool:
                raise ValueError('Неверный признак шрифта')
        if 'size' in updates:
            bounded(updates['size'],1,200)
        info=self.sheet['rows'].get(r,{})
        prev=info.get('cells',{}).get(c,{})
        if prev.get('special'):
            raise ValueError('Ячейка со значением или картинкой доступна только для чтения')
        gid=info.get('grid','')
        grid=self.sheet['grids'][gid]
        inherited=[self.sheet['default'],grid['cols'].get(c,0),info.get('f',0)]
        if 'borders' in updates:
            if any(m['grid']==gid and m['c']<=c<=m['c']+m['w'] for m in self.column_merges):
                raise ValueError('Нельзя менять границы в объединённых колонках')
            borders=self.borders(prev.get('f',0),updates['borders'],inherited)
            if not borders and len(updates)==1:
                return False
            updates=dict(updates,borders=borders)
        row=self.row(r)
        if r not in self.cells:
            items={}
            idx=-1
            for current in children(row,'c'):
                idx=int(value(current,'i',str(idx+1)))
                items[idx]=current
            self.cells[r]=sorted(items),items
        indices,items=self.cells[r]
        if c not in items:
            item=self.doc.createElement('c')
            i=bisect_left(indices,c)
            if c!=(indices[i-1]+1 if i else 0):
                put(item,'i',c)
            row.insertBefore(item,items[indices[i]] if i<len(indices) else None)
            indices.insert(i,c)
            items[c]=item
        cell=ensure(items[c],'c')
        if first(cell,'f') is None:
            put(cell,'f',0,('tl','parameter','detailParameter'))
        font=-1
        for ix in [*inherited,prev.get('f',0)]:
            font=int(self.sheet['formats'][ix].get('font',font))
        self.style(cell,'f',updates,prev.get('f',0),font)
        if 'value' in updates or 'type' in updates:
            text=verify_text(updates.get('value',prev.get('value','')))
            if updates.get('type',prev.get('type'))=='Parameter':
                if not re.fullmatch(r'[^\W\d]\w*',text):
                    raise ValueError('Укажите имя параметра без пробелов и угловых скобок')
                remove(cell,'tl')
                put(cell,'parameter',text,('detailParameter',))
            else:
                remove(cell,'parameter')
                tl=ensure(cell,'tl',('detailParameter',))
                locales=children(tl,'item')
                lang=next((el for el in locales if value(el,'lang')==self.language),None)
                if self.settings is not None and len(locales)==1 and value(locales[0],'lang')=='ru':
                    lang=locales[0]
                if self.root.getAttribute('xmlns:v8')!=CORE:
                    tl.setAttribute('xmlns:v8',CORE)
                if not lang:
                    lang=tl.appendChild(self.doc.createElement('v8:item'))
                    put(lang,'v8:lang',self.language)
                put(lang,'v8:content',text)
        if 'detail' in updates:
            if updates['detail']:
                put(cell,'detailParameter',verify_text(updates['detail']))
            else:
                remove(cell,'detailParameter')
        return True

    def area(self, index, edit, widths):
        if index.startswith('new'):
            if edit.keys()!={'name','r','end','c','right','grid'}:
                raise ValueError('Нужны координаты области')
            gid=edit['grid']
            if not isinstance(gid,str) or gid not in self.sheet['grids']:
                raise ValueError('Неизвестная сетка колонок')
            r=bounded(edit['r'],-1,self.sheet['viewHeight']-1)
            c=bounded(edit['c'],-1,self.sheet['grids'][gid]['viewSize']-1)
            end=bounded(edit['end'],r,self.sheet['viewHeight']-1 if r>=0 else -1)
            right=bounded(edit['right'],c,self.sheet['grids'][gid]['viewSize']-1 if c>=0 else -1)
            if c<0 and (r<0 or gid):
                raise ValueError('Выберите строки или колонки')
            if c>=0:
                if r>=0 and any(self.sheet['rows'].get(i,{}).get('grid','')!=gid for i in range(r,end+1)):
                    raise ValueError('Выбраны разные сетки колонок')
                widths[gid]=max(widths.get(gid,0),right+1)
            item=self.doc.createElement('namedItem')
            self.typed(item,'NamedItemCells')
            area=ensure(item,'area')
            put(area,'type','Rows' if c<0 else 'Columns' if r<0 else 'Rectangle')
            for tag,n in [('beginRow',r),('endRow',end),('beginColumn',c),('endColumn',right)]:
                put(area,tag,n)
            if gid:
                put(area,'columnsID',gid)
        else:
            old=self.areas[bounded(int(index),0,len(self.areas)-1)]
            if first(old,'area') is None or old in self.removed:
                raise ValueError('Нет такой области')
            self.removed.add(old)
            if edit.keys()=={'remove'} and edit['remove'] is True:
                return 0
            if edit.keys()!={'name'}:
                raise ValueError('Неверные свойства области')
            item=old.cloneNode(True)
            end=-1
        name=verify_text(edit['name'])
        if not re.fullmatch(r'[^\W\d]\w*',name):
            raise ValueError('Некорректное имя области')
        if re.fullmatch(r'R\d+(?:C\d+)?|C\d+',name,re.I):
            raise ValueError('Имя области не должно совпадать с адресом')
        put(item,'name',name,('area',))
        anchor=next((el for el in children(self.root,'namedItem')
                     if el not in self.removed and value(el,'name').casefold()>name.casefold()),None)
        self.add(item,anchor)
        return end+1

    def edit(self, changes, dump):
        if not isinstance(changes,dict) or len(changes)>MAX_CELLS:
            raise ValueError('Неверный список изменений макета')
        if not changes:
            return self.raw
        self.settings = None
        self.prepare_language(dump)
        merges={(item['r'],item['c']):node for item,node in
                zip(self.sheet['merges'],children(self.root,'merge'))}
        rects={(m['r'],m['c']):(m['h'],m['w']) for m in self.sheet['merges']}
        height=self.sheet['height']
        widths={}
        for key,v in changes.items():
            if not isinstance(v,dict) or not v:
                raise ValueError('Нет свойств для записи')
            if re.fullmatch(r'area:(?:new)?\d+',key):
                height=max(height,self.area(key.split(':')[1],v,widths))
                continue
            match=re.fullmatch(r'(?:(row|col|merge):)?(\d+)(?::(\d+))?',key)
            if not match:
                raise ValueError('Неверный адрес ячейки')
            kind=match[1]
            r=bounded(int(match[2]),0,self.sheet['viewHeight']-1)
            info=self.sheet['rows'].get(r,{})
            gid=info.get('grid','')
            grid=self.sheet['grids'][gid]
            if kind=='row' and match[3] is None and v.keys()=={'height'}:
                bounded(v['height'],1,6000)
                self.style(self.row(r),'formatIndex',v,info.get('f',0))
                height=max(height,r+1)
                continue
            c=bounded(int(match[3] or '-1'),0,grid['viewSize']-1)
            h=w=0
            if not kind:
                if (r>=self.sheet['height'] or c>=grid['size']) and v in ({'value':''},{'value':'','type':'Text'}):
                    continue
                if not self.cell(r,c,v):
                    continue
            elif kind=='col' and v.keys()=={'width'}:
                bounded(v['width'],1,6000)
                columns=self.columns(gid)
                item=next((a for a in children(columns,'columnsItem') if int(value(a,'index','0'))==c),None)
                if not item:
                    item=self.doc.createElement('columnsItem')
                    put(item,'index',c)
                    columns.insertBefore(item,next((a for a in children(columns,'columnsItem')
                                                    if int(value(a,'index','0'))>c),None))
                self.style(ensure(item,'column'),'formatIndex',v,grid['cols'].get(c,0))
                self.changed.add(columns)
            elif kind=='merge' and v.keys()=={'w','h'}:
                h=bounded(v['h'],0,self.sheet['viewHeight']-r-1)
                w=bounded(v['w'],0,grid['viewSize']-c-1)
                if (r,c) in merges:
                    self.removed.add(merges[r,c])
                    del rects[r,c]
                if not (h or w):
                    continue
                if any(self.sheet['rows'].get(i,{}).get('grid','')!=gid for i in range(r,r+h+1)):
                    raise ValueError('Нельзя объединить разные сетки колонок')
                if any(y<=r+h and y+dy>=r and x<=c+w and x+dx>=c for (y,x),(dy,dx) in rects.items()):
                    raise ValueError('Область пересекает существующее объединение')
                rects[r,c]=(h,w)
                m=self.doc.createElement('merge')
                for k,n in [('r',r),('c',c),('h',h),('w',w)]:
                    if n or k in ('r','c'):
                        put(m,k,n)
                self.add(m)
            else:
                raise ValueError('Недопустимое изменение макета')
            if kind!='col':
                height=max(height,r+h+1)
            widths[gid]=max(widths.get(gid,0),c+w+1)
        self.grow(height,widths)
        names=Counter(value(a,'name').casefold() for a in children(self.root,'namedItem') if a not in self.removed)
        if any(names[value(a,'name').casefold()]>1 for a in self.changed if a.localName=='namedItem'):
            raise ValueError('Имя области должно быть уникальным')
        return self.serialize()

    def records(self):
        # Merge new rows in one pass. DOM insertBefore scans all preceding siblings.
        extra=iter(sorted(r for r,node in self.rows.items() if node.parentNode is None))
        r=next(extra,None)
        for node in children(self.root):
            if r is not None and node.localName=='rowsItem':
                index=int(value(node,'index','0'))
                while r is not None and r<index:
                    yield self.rows[r]
                    r=next(extra,None)
            yield node
            if node is self.last_row and r is not None:
                yield self.rows[r]
                yield from (self.rows[i] for i in extra)
                r=None

    def serialize(self):
        if not self.changed and not self.removed:
            return self.raw
        if self.settings is not None:
            self.repair_language()
        offsets=_spans(self.raw,{'0.'+str(i) for i in range(len(self.original))},whole=True)
        spans={el:offsets['0.'+str(i)] for i,el in enumerate(self.original)}
        out=bytearray()
        pos=0
        eol=b'\r\n' if b'\r\n' in self.raw else b'\n'
        if eol+b'\t<' in self.raw:
            for changed in self.changed:
                indent_record(changed)
        pending=[]
        for el in self.records():
            if el not in spans:
                pending.append(el)
                continue
            if not pending and el not in self.changed and el not in self.removed:
                continue
            start,end=spans[el]
            out.extend(self.raw[pos:start])
            for extra in pending:
                out.extend(extra.toxml(encoding='utf-8').replace(b'\n',eol)+eol+b'\t')
            pending.clear()
            if el not in self.removed:
                out.extend(el.toxml(encoding='utf-8').replace(b'\n',eol) if el in self.changed else self.raw[start:end])
            elif out.endswith(eol+b'\t'):
                del out[-len(eol)-1:]
            pos=end
        if pending:
            end=spans[self.original[-1]][1]
            out.extend(self.raw[pos:end])
            for el in pending:
                out.extend(eol+b'\t'+el.toxml(encoding='utf-8').replace(b'\n',eol))
            pos=end
        out.extend(self.raw[pos:])
        ET.fromstring(out)
        return bytes(out)


def patch(raw, changes, dump=None):
    if b'<!DOCTYPE' in raw or b'\0' in raw:
        raise ValueError('Ожидался XML в UTF-8 без DTD')
    with minidom.parseString(raw) as doc:
        return SheetWriter(raw,doc).edit(changes, dump)
