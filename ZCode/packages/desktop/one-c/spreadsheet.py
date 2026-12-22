"""Project Designer spreadsheet XML and patch only explicit edits to the selected revision."""
import re
import xml.etree.ElementTree as ET
from xml.dom import minidom

from metadata import localized, xml
from properties import _spans

NS = 'http://v8.1c.ru/8.2/data/spreadsheet'
CORE = 'http://v8.1c.ru/8.1/data/core'
SPARE = 2
MAX_ROWS, MAX_COLUMNS, MAX_CELLS = 100000, 16384, 180000
FIELDS = 'font border leftBorder topBorder rightBorder bottomBorder height width horizontalAlignment verticalAlignment textPlacement fillType'.split()


def is_template(path):
    return path.name.lower() in ('template.xml','commontemplate.xml') and path.parent.name.lower()=='ext'


def integer(el, path, default=0):
    return int(el.findtext(path) or default)


def project(raw):
    if b'<!DOCTYPE' in raw or b'\0' in raw or NS.encode() not in raw[:4096]:
        raise ValueError('Ожидался макет табличного документа')
    root = xml(raw)
    if root.tag != 'document':
        raise ValueError('Ожидался табличный документ')
    formats = [{}] + [{e.tag:e.text for e in f if e.text} for f in root.findall('format')]
    fonts = [f.attrib for f in root.findall('font')]
    lines = [dict(style=e.findtext('style','Solid'), width=e.get('width','1')) for e in root.findall('line')]
    default = integer(root,'defaultFormatIndex')
    grids = {}
    for node in root.findall('columns'):
        cols = {integer(c,'index'):integer(c,'column/formatIndex') for c in node.findall('columnsItem')}
        grids[node.findtext('id','')] = dict(cols=cols, size=max(integer(node,'size'),max(cols,default=-1)+1))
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
            value = cell.findtext('parameter','') if kind=='Parameter' else localized(cell,'tl')
            special = cell.find('v') is not None or cell.find('pictureParameter') is not None
            if special and not value:
                value = cell.findtext('v') or cell.findtext('pictureParameter','')
            cells[col] = dict(f=f, type=kind, value=value or '', detail=cell.findtext('detailParameter',''), special=special)
        grid['size'] = max(grid['size'],col+1)
        rows[integer(item,'index')] = dict(grid=gid, f=rf, cells=cells)
    merges = []
    for node in root.findall('merge'):
        m = {k:integer(node,k) for k in ('r','c','w','h')}
        merges.append(m)
        grid = grids.get(rows.get(m['r'],{}).get('grid',''),grids[''])
        grid['size'] = max(grid['size'],m['c']+m['w']+1)
    areas = []
    for i, node in enumerate(root.findall('namedItem')):
        a = node.find('area')
        if a is not None:
            areas.append(dict(index=i,name=node.findtext('name',''),type=a.findtext('type',''),
                r=integer(a,'beginRow',-1), end=integer(a,'endRow',-1),
                c=integer(a,'beginColumn',-1), right=integer(a,'endColumn',-1)))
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
    return dict(rows=rows,grids=grids,formats=formats,fonts=fonts,lines=lines,default=default,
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


class SheetWriter:
    """Preserve the root and untouched XML records including prefix declarations and BOM."""
    def __init__(self, raw, doc):
        self.raw=raw
        self.sheet=project(raw)
        self.doc=doc
        self.root=doc.documentElement
        if self.root.namespaceURI!=NS or self.root.prefix:
            raise ValueError('Запись этого варианта XML табличного документа не поддерживается')
        self.original=children(self.root)
        self.changed=set()
        self.removed=set()
        self.fonts=children(self.root,'font')
        self.formats=children(self.root,'format')
        self.grids={value(g,'id'):g for g in children(self.root,'columns')}
        self.rows={int(value(r,'index','0')):r for r in children(self.root,'rowsItem')}
        self.cache={}
        self.areas=children(self.root,'namedItem')

    def add(self, node, anchor=None):
        if anchor is None:
            sequence='languageSettings columns rowsItem templateMode defaultFormatIndex height vgRows merge namedItem drawing printSettings line font format'.split()
            later=sequence[sequence.index(node.localName)+1:]
            anchor=next((el for el in children(self.root) if el.localName in later),None)
        self.root.insertBefore(node,anchor)
        self.changed.add(node)

    def style(self, parent, tag, updates, fmt=0, font=0):
        """Copy-on-write for shared fonts and formats. Index zero means no explicit format."""
        props={}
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
                    for k,v in dict(faceName='Arial',height='10',kind='Absolute',scale='100').items():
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
            for k,v in props.items():
                put(node,k,v,FIELDS[FIELDS.index(k)+1:])
            self.formats.append(node)
            self.add(node)
            self.cache[key]=len(self.formats)
        put(parent,tag,self.cache[key],('c','tl','v','parameter','detailParameter','pictureParameter'))

    def row(self, r):
        if r not in self.rows:
            item=self.doc.createElement('rowsItem')
            put(item,'index',r)
            anchor=next((self.rows[k] for k in sorted(self.rows) if k>r),None)
            # 末行之后可能紧跟图片或页眉，新行仍须放在 rowsItem 序列中。
            if anchor is None and self.rows:
                anchor=self.rows[max(self.rows)].nextSibling
            self.add(item,anchor)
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
            if size>self.sheet['grids'][gid]['size']:
                node=self.columns(gid)
                put(node,'size',size,('columnsItem',))
                self.changed.add(node)

    def cell(self, r, c, updates):
        if updates.keys()-{'type','value','align','wrap','detail','bold','italic','underline','size'}:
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
        row=self.row(r)
        idx=-1
        item=None
        for current in children(row,'c'):
            idx=int(value(current,'i',str(idx+1)))
            if idx==c:
                item=current
                break
            if idx>c:
                break
        if item is None:
            item=self.doc.createElement('c')
            put(item,'i',c)
            row.insertBefore(item,current if idx>c else None)
        cell=ensure(item,'c')
        if first(cell,'f') is None:
            put(cell,'f',0,('tl','parameter','detailParameter'))
        font=0
        grid=self.sheet['grids'].get(info.get('grid',''),{})
        for ix in [self.sheet['default'],grid.get('cols',{}).get(c,0),info.get('f',0),prev.get('f',0)]:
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
                lang=next((el for el in locales if value(el,'lang')=='ru'),locales[0] if locales else None)
                if not lang:
                    if self.root.getAttribute('xmlns:v8')!=CORE:
                        tl.setAttribute('xmlns:v8',CORE)
                    lang=ensure(tl,'v8:item')
                    put(lang,'v8:lang','ru')
                put(lang,'v8:content',text)
        if 'detail' in updates:
            if updates['detail']:
                put(cell,'detailParameter',verify_text(updates['detail']))
            else:
                remove(cell,'detailParameter')

    def edit(self, changes):
        if not isinstance(changes,dict) or len(changes)>10000:
            raise ValueError('Неверный список изменений макета')
        merges={(item['r'],item['c']):node for item,node in
                zip(self.sheet['merges'],children(self.root,'merge'))}
        rects={(m['r'],m['c']):(m['h'],m['w']) for m in self.sheet['merges']}
        height=self.sheet['height']
        widths={}
        for key,v in changes.items():
            if not isinstance(v,dict) or not v:
                raise ValueError('Нет свойств для записи')
            if re.fullmatch(r'area:\d+',key) and v.keys()=={'name'}:
                area=self.areas[int(key.split(':')[1])]
                name=verify_text(v['name'])
                if not re.fullmatch(r'[^\W\d]\w*',name):
                    raise ValueError('Некорректное имя области')
                put(area,'name',name)
                self.changed.add(area)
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
                self.cell(r,c,v)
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
        names=[value(a,'name').casefold() for a in self.areas if a in self.changed]
        if names:
            all_names=[value(a,'name').casefold() for a in self.areas]
            if any(all_names.count(name)>1 for name in names):
                raise ValueError('Имя области должно быть уникальным')
        return self.serialize()

    def serialize(self):
        if not self.changed and not self.removed:
            return self.raw
        offsets=_spans(self.raw,{'0.'+str(i) for i in range(len(self.original))},whole=True)
        spans={el:offsets['0.'+str(i)] for i,el in enumerate(self.original)}
        out=bytearray()
        pos=0
        eol=b'\r\n' if b'\r\n' in self.raw else b'\n'
        pending=[]
        for el in children(self.root):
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


def patch(raw, changes):
    if b'<!DOCTYPE' in raw or b'\0' in raw:
        raise ValueError('Ожидался XML в UTF-8 без DTD')
    with minidom.parseString(raw) as doc:
        return SheetWriter(raw,doc).edit(changes)
