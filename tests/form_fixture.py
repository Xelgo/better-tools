"""Disposable form and module shared by browser and packaged IDE tests."""
from uuid import uuid4


def name():
    return "М" + uuid4().hex[:9]


def write(root, path, text):
    file = root / path
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(text, encoding="utf-8-sig")


def descriptor(kind, key, children="", properties=""):
    return (f'<MetaDataObject version="2.20" xmlns:xr="xr" xmlns:v8="v8" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" xmlns:xs="http://www.w3.org/2001/XMLSchema"><{kind} uuid="{uuid4()}"><Properties>'
            f'<Name>{key}</Name><Comment/>{properties}</Properties><ChildObjects>{children}</ChildObjects>'
            f'</{kind}></MetaDataObject>')


def project(root, controls="", extra="", column_count=3, *, autofill=False):
    doc, form, main, attr, table, command = (name() for _ in range(6))
    base = f"Documents/{doc}"
    path = f"{base}/Forms/{form}"
    write(root, "Configuration.xml", descriptor("Configuration", name(), f"<Document>{doc}</Document>{extra}"))

    def member(kind, key, children=""):
        return (f'<{kind} uuid="{uuid4()}"><Properties><Name>{key}</Name><Comment/>'
                '<Type><Type>xs:string</Type></Type></Properties>'
                f'<ChildObjects>{children}</ChildObjects></{kind}>')

    columns = [name() for _ in range(column_count)]
    children = (member("Attribute", attr) +
                member("TabularSection", table, "".join(member("Attribute", c) for c in columns)) +
                f'<Form>{form}</Form>')
    write(root, base + ".xml", descriptor("Document", doc, children,
          f"<Posting>Allow</Posting><DefaultObjectForm>Document.{doc}.Form.{form}</DefaultObjectForm>"))
    write(root, path + ".xml", descriptor("Form", form))
    module = f"Процедура {name()}() Экспорт\n    Возврат;\nКонецПроцедуры\n"
    for file in [base + "/Ext/ObjectModule.bsl", base + "/Ext/ManagerModule.bsl", path + "/Ext/Form/Module.bsl"]:
        write(root, file, module)
    if not controls:
        cells = f'<LabelField name="{name()}" id="16"><DataPath>{main}.{table}.LineNumber</DataPath></LabelField>'
        cells += "".join(f'<InputField name="{name()}" id="{20+i}"><DataPath>{main}.{table}.{c}</DataPath>'
                        '</InputField>' for i,c in enumerate(columns))
        controls = f"""
        <InputField name="{name()}" id="1"><DataPath>{main}.{attr}</DataPath></InputField>
        <Pages name="{name()}" id="2"><ChildItems>
          <Page name="{name()}" id="3"><ChildItems>
            <Table name="{name()}" id="4"><DataPath>{main}.{table}</DataPath><AutoCommandBar name="{name()}" id="8"/><ChildItems>{cells}</ChildItems></Table>
          </ChildItems></Page>
          <Page name="{name()}" id="5"><ChildItems>
            <InputField name="{name()}" id="6"><DataPath>{main}.Number</DataPath></InputField>
          </ChildItems></Page>
        </ChildItems></Pages>"""
    write(root, path + "/Ext/Form.xml", f"""<Form version="2.20" xmlns:v8="v8" xmlns:xr="xr">
        <AutoCommandBar name="{name()}" id="-1"><Autofill>{str(autofill).lower()}</Autofill><ChildItems>
        <ButtonGroup name="{name()}" id="7"><CommandSource>Form</CommandSource><ChildItems>
        <Button name="{name()}" id="9"><CommandName>Form.StandardCommand.Write</CommandName></Button>
        </ChildItems></ButtonGroup></ChildItems></AutoCommandBar>
        <ChildItems>{controls}</ChildItems>
        <Attributes><Attribute name="{main}" id="1"><Type><Type>cfg:DocumentObject.{doc}</Type></Type>
        <MainAttribute>true</MainAttribute></Attribute></Attributes>
        <Commands><Command name="{command}" id="1"/></Commands></Form>""")
    return dict(doc=doc, form=form, main=main, attr=attr, table=table, columns=columns, command=command, path=path)


def basis_project(root):
    target = name()
    data = project(root, extra=f"<Document>{target}</Document>", autofill=True)
    write(root, f"Documents/{target}.xml", descriptor("Document", target, properties=
          f'<BasedOn><xr:Item xsi:type="xr:MDObjectRef">Document.{data["doc"]}</xr:Item></BasedOn>'))
    return data
