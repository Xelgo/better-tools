"""Document register suggestions use the current object's references and adopted base."""

from test_mcp_modules import McpArea, PURPOSE
from check_forms import descriptor, expect, write


def document(root, name, records, adopted=False):
    refs = "".join(f"<xr:Item>{record}</xr:Item>" for record in records)
    props = "<ObjectBelonging>Adopted</ObjectBelonging>" if adopted else ""
    write(root, f"Documents/{name}.xml", descriptor("Document", name,
          properties=props + f"<RegisterRecords>{refs}</RegisterRecords>"))
    path = f"Documents/{name}/Ext/ObjectModule.bsl"
    write(root, path, "Движения.\nRegisterRecords.Stock\nЭтотОбъект.Движения.\nДвиже\n")
    return path


class DocumentRecords(McpArea):
    def test_register_suggestions(self):
        main, ext = self.folder / "Учёт", self.folder / "Дополнение"
        docs = "<Document>Заказ</Document>"
        write(main, "Configuration.xml", descriptor("Configuration", main.name, docs +
              "<AccumulationRegister>Остатки</AccumulationRegister><InformationRegister>Stocks</InformationRegister>"
              "<InformationRegister>Чужой</InformationRegister>"))
        path = document(main, "Заказ", ["AccumulationRegister.Остатки", "InformationRegister.Stocks"])
        self.attach("configuration", main)
        write(ext, "Configuration.xml", descriptor("Configuration", ext.name, docs +
              "<Document>Чек</Document><InformationRegister>Цены</InformationRegister>", PURPOSE))
        document(ext, "Заказ", ["InformationRegister.Цены"], adopted=True)
        own = document(ext, "Чек", ["InformationRegister.Цены"])
        prefix = "@" + self.attach("extension", ext, owner="main") + "/"
        with self.page() as page:
            def suggestions(line):
                page.keyboard.press("Escape")
                page.evaluate("n => jumpLine(n, editor.getModel().getLineMaxColumn(n))", line)
                page.keyboard.press("Control+Space")
                return page.locator("#editor .suggest-widget.visible .monaco-list-row")

            self.open_module(page, path)
            rows = suggestions(1)
            expect(rows.filter(has_text="Остатки")).to_be_visible()
            expect(rows.filter(has_text="Stocks")).to_be_visible()
            expect(rows.filter(has_text="Чужой")).to_have_count(0)
            rows = suggestions(2)
            expect(rows.filter(has_text="Stocks")).to_be_visible()
            expect(rows.filter(has_text="Остатки")).to_have_count(0)
            expect(suggestions(4).filter(has_text="Движения")).to_be_visible()
            self.open_module(page, prefix + path)
            rows = suggestions(3)
            expect(rows.filter(has_text="Цены")).to_be_visible()
            expect(rows.filter(has_text="Остатки")).to_be_visible()
            self.open_module(page, prefix + own)
            rows = suggestions(1)
            expect(rows.filter(has_text="Цены")).to_be_visible()
            expect(rows.filter(has_text="Остатки")).to_have_count(0)
            page.keyboard.press("Escape")
            doc = ext / "Documents/Чек.xml"
            doc.write_bytes(doc.read_bytes().replace("<xr:Item>InformationRegister.Цены</xr:Item>".encode(), b""))
            page.wait_for_function("""async () => {
                const result = await bslContext.complete(active.model, editor.getPosition(), {}, {});
                return !result.suggestions.some(s => s.label === "Цены");
            }""", polling=150)
