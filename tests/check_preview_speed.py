"""Замеры предпросмотра. Запускать по очереди для разных каталогов IDE на одном узле CI."""

import argparse
import json
import math
import os
import statistics
import subprocess
import sys
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from playwright.sync_api import sync_playwright

HERE = Path(__file__).resolve().parent
APP = Path("ZCode/packages/desktop/one-c")
LOOKS = ("taxi", "light", "dark")


def fixture(root, size):
    from check_forms import descriptor, write

    name = f"Пример{size}"
    write(root, "Configuration.xml", descriptor("Configuration", "Замеры", f"<CommonForm>{name}</CommonForm>"))
    write(root, f"CommonForms/{name}.xml", descriptor("CommonForm", name))
    count = size - 45
    attrs = "".join(f'<Attribute name="Данные{i}" id="{i}"><Type><v8:Type>xs:string</v8:Type></Type></Attribute>'
                    for i in range(1, count + 1))

    def fields(start, end):
        return "".join(f'<InputField name="Поле{i}" id="{i}"><DataPath>Данные{i}</DataPath>'
                       '<Width>16</Width><HorizontalStretch>false</HorizontalStretch></InputField>'
                       for i in range(start, end))

    cells = "".join(f'<InputField name="Ячейка{i}" id="{count+5+i}"><DataPath>Строки.Колонка{i}</DataPath>'
                    '</InputField>' for i in range(1, 41))
    cols = "".join(f'<Column name="Колонка{i}" id="{i}"><Type><v8:Type>xs:string</v8:Type></Type></Column>'
                   for i in range(1, 41))
    mid = 2 + count // 2
    write(root, f"CommonForms/{name}/Ext/Form.xml", f"""<Form version="2.20" xmlns:v8="v8" xmlns:xr="xr"
        xmlns:xs="http://www.w3.org/2001/XMLSchema" xmlns:cfg="cfg">
        <ChildItems>{fields(1, 3)}
        <PictureDecoration name="Знак" id="{count+1}"><Picture><xr:Ref>StdPicture.Write</xr:Ref></Picture>
        <PictureSize>RealSize</PictureSize></PictureDecoration>
        <Pages name="Разделы" id="{count+2}"><ChildItems>
        <Page name="Состав" id="{count+3}"><ChildItems>
        <Table name="Таблица" id="{count+4}"><DataPath>Строки</DataPath><ChildItems>{cells}</ChildItems></Table>
        {fields(3, mid)}</ChildItems></Page>
        <Page name="Дополнительно" id="{count+5}"><ChildItems>{fields(mid, count+1)}</ChildItems></Page>
        </ChildItems></Pages></ChildItems>
        <Attributes>{attrs}<Attribute name="Строки" id="{count+1}"><Type><v8:Type>cfg:ValueTable</v8:Type></Type>
        <Columns>{cols}</Columns></Attribute></Attributes></Form>""")
    return f"CommonForms/{name}.xml"


def serve(app_dir, root):
    """Время в обработчиках и разбор XML передаём через Server-Timing только в процессе замера."""
    sys.path.insert(0, str(app_dir))
    import app

    stats = threading.local()

    def instrument(obj, name, key):
        original = getattr(obj, name)

        def measured(*args, **kwargs):
            start = time.perf_counter()
            try:
                return original(*args, **kwargs)
            finally:
                elapsed = 1000 * (time.perf_counter() - start)
                setattr(stats, key, getattr(stats, key, 0) + elapsed)
        setattr(obj, name, measured)

    for obj, name, key in [(app.ET, "fromstring", "xml"), (app.ET, "parse", "xml"),
                           (app, "inspect_xml", "inspect"), (app, "document", "python"),
                           (app, "save", "draft"), (app.Dump, "form", "model")]:
        instrument(obj, name, key)
    reply = app.Handler.reply

    def timed(handler, payload, status=200, mime="application/json; charset=utf-8", headers=()):
        timing = ", ".join(f"{k};dur={v:.3f}" for k, v in vars(stats).items())
        if timing:
            headers = [*headers, ("Server-Timing", timing)]
        return reply(handler, payload, status, mime, headers)

    app.Handler.reply = timed
    app.run(root, 0, True)


@contextmanager
def server(app_dir, root, work):
    env = dict(os.environ, ZCODE_DATA_BASE_DIR=str(work / "profile"), ONEC_NO_LSP="1", ONEC_SYSTEM_LANGUAGE="ru-RU")
    with subprocess.Popen([sys.executable, "-B", str(Path(__file__).resolve()), "--serve", str(app_dir), str(root)],
                          env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as proc:
        try:
            url = proc.stdout.readline().strip()
            if not url.startswith("http"):
                raise RuntimeError("Сервер не запустился")
            yield url
        finally:
            proc.stdin.close()
            try:
                proc.wait(timeout=15)
            except subprocess.TimeoutExpired:
                proc.kill()
                raise


def editor(browser, url, width):
    page = browser.new_page(viewport={"width": width, "height": 1000})
    page.set_default_timeout(90000)
    page.goto(url)
    page.wait_for_selector("#tree .row")
    page.evaluate("() => window.editorReady")
    page.evaluate((HERE / "preview_speed.js").read_text(encoding="utf8"))
    return page


def bench(page, path, look, count, only):
    session = page.context.new_cdp_session(page)
    session.send("Performance.enable")

    def metrics():
        return {m["name"]: m["value"] for m in session.send("Performance.getMetrics")["metrics"]}

    def sample(op):
        before = metrics()
        row = page.evaluate("args => measureForm.run(args)", dict(op=op, path=path, look=look))
        after = metrics()
        for key in ("LayoutDuration", "RecalcStyleDuration", "ScriptDuration"):
            row[key] = 1000 * (after[key] - before[key])
        row["heapMB"] = after["JSHeapUsedSize"] / 2**20
        return row

    def summarize(op, rows):
        out = {}
        for k in sorted(set().union(*rows)):
            values = sorted(r.get(k, 0) for r in rows)
            out[k] = [round(statistics.median(values), 2), round(values[math.ceil(.95 * len(values)) - 1], 2)]
        return dict(op=op, n=len(rows), look=look, **out)

    for op in ("open", "preview", "tree", "arrow", "width", "title", "page", "look", "resize", "step", "same"):
        measured = not only or op in only
        if not measured and op != "open":
            continue
        if op in ("same", "step") and op not in only:
            continue
        rounds = count if measured else 0
        values, undo = [], []
        for i in range(-2 if measured else -1, rounds):
            if op == "open" or i == -2:
                page.evaluate("op => measureForm.prepare(op)", op)
            row = sample(op)
            if i >= 0:
                values.append(row)
            if op in ("title", "width"):
                back = sample("undo")
                if i >= 0:
                    undo.append(back)
        if measured:
            yield summarize(op, values)
            if undo:
                yield summarize("undo-" + op, undo)
        if op == "open":
            page.evaluate("() => measureForm.pick()")
        if op in ("look", "resize", "page") and rounds % 2:
            sample(op)
    session.detach()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app", type=Path, default=APP)
    parser.add_argument("--root", type=Path)
    parser.add_argument("--cases", type=Path)
    parser.add_argument("--sizes", default="50,300,1500")
    parser.add_argument("--looks", default=",".join(LOOKS))
    parser.add_argument("--count", type=int, default=16)
    parser.add_argument("--label", default="head")
    parser.add_argument("--only", default="")
    args = parser.parse_args()
    with TemporaryDirectory() as tmp, sync_playwright() as pw:
        work = Path(tmp).resolve()
        browser = pw.chromium.launch()
        cases = json.loads(args.cases.read_text(encoding="utf8")) if args.cases else {}
        for size in args.sizes.split(","):
            root = args.root or work / size
            path = cases[size] if cases else fixture(root, int(size))
            with server(args.app.resolve(), root.resolve(), work / size) as url:
                for look in args.looks.split(","):
                    page = editor(browser, url, 1900)
                    try:
                        for result in bench(page, path, look, args.count, args.only.split(",") if args.only else []):
                            print("MEASURE", json.dumps(dict(label=args.label, size=size, **result)), flush=True)
                    finally:
                        page.close()
        browser.close()


if __name__ == "__main__":
    if sys.argv[1:2] == ["--serve"]:
        serve(Path(sys.argv[2]), Path(sys.argv[3]))
    else:
        main()
