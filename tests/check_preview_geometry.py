"""Снять или сверить геометрию одной и той же выборки на двух версиях IDE.

Эталон для Ubuntu 24.04 снят на a355cbbf в Chromium из ci/requirements.txt.
Для обновления на проверенной версии укажите --sizes 50 с --write.
python tests/check_preview_geometry.py --write reference.json --app <каталог исходной IDE>
python tests/check_preview_geometry.py --compare reference.json --app <каталог новой IDE>
"""

import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from check_preview_speed import APP, LOOKS, editor, fixture, server, sync_playwright

# Обходим всё поддерево по порядку, включая скрытые элементы, подписи и вложенные картинки.
SNAPSHOT = """async () => {
  const {root, tick} = measureForm;
  const view = root().ownerDocument.defaultView;
  await Promise.all([document.fonts.ready, view.document.fonts.ready]);
  await Promise.all([...root().querySelectorAll("img")].map(img => img.decode().catch(() => {})));
  // После resize движок в следующих кадрах подгоняет таблицу и расставляет подписи.
  let quiet = 0;
  const observer = new MutationObserver(() => { quiet = 0; });
  observer.observe(root(), {attributes: true, childList: true, subtree: true});
  try {
    for (let i = 0; i < 120 && quiet < 4; i++) {
      await tick();
      // Пока действует задержка изменения размера, DOM старой сцены тоже неподвижен.
      const frame = view.frameElement;
      if (frame.request || frame.resizeRequest) quiet = 0;
      else quiet++;
    }
    if (quiet < 4) throw Error("Разметка продолжает меняться");
  } finally {
    observer.disconnect();
  }
  const rows = [];
  for (const el of [root(), ...root().querySelectorAll("*")]) {
    const rect = el.getBoundingClientRect();
    const style = view.getComputedStyle(el);
    const text = [...el.childNodes].filter(n => n.nodeType === 3).map(n => n.data);
    const picture = [el.currentSrc || el.getAttribute("src"), el.getAttribute("href"),
      el.getAttribute("xlink:href"), style.backgroundImage, style.maskImage, el.naturalWidth, el.naturalHeight,
      el.localName === "canvas" ? el.toDataURL() : null, el.getAttribute("d"), el.getAttribute("points")];
    rows.push([el.localName, el.dataset?.id, el.dataset?.control, el.dataset?.name, el.childElementCount,
      Math.round(rect.x), Math.round(rect.y), Math.round(rect.width), Math.round(rect.height),
      style.display, style.visibility, style.opacity, el.hidden, text, el.value, el.checked, el.placeholder, picture]);
  }
  if (rows.length < 2 || !root().closest("#form-preview")) throw Error("Нет элементов движка");
  // Из браузера передаём только размер и отпечаток. Тексты формы остаются на странице.
  const bytes = new TextEncoder().encode(JSON.stringify(rows));
  const digest = await crypto.subtle.digest("SHA-256", bytes);
  return [rows.length, Array.from(new Uint8Array(digest), x => x.toString(16).padStart(2, "0")).join("")];
}"""


def capture(page, path, widths, looks, both):
    page.evaluate("() => measureForm.prepare('open')")
    page.evaluate("a => measureForm.run(a)", dict(op="open", path=path, look=looks[0]))
    for i, look in enumerate(looks):
        if i:
            page.evaluate("v => { $('formLook').value=v; $('formLook').dispatchEvent(new Event('change')); }", look)
            page.wait_for_function("""v => {
                const f = $('preview').firstElementChild;
                return f?.drawn?.look === v && !f.request;
            }""", arg=look)
        for width in widths:
            page.set_viewport_size({"width": width, "height": 1000})
            page.evaluate("async () => { await measureForm.tick(); await measureForm.tick(); }")
            if both:
                # Эталон включает скрытые элементы. Заполняем их без переключения вкладки,
                # чтобы снимок сохранил начальную раскладку первой страницы.
                page.evaluate("""() => {
                    for (const panel of measureForm.root().querySelectorAll('[role=tabpanel]'))
                        panel._fpFill?.();
                }""")
            for tab in range(2 if both else 1):
                if both:
                    page.evaluate("i => measureForm.pages()[i].click()", tab)
                yield f"{look}-{width}-{tab}", page.evaluate(SNAPSHOT)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--write", type=Path)
    mode.add_argument("--compare", type=Path)
    parser.add_argument("--app", type=Path, default=APP)
    parser.add_argument("--root", type=Path)
    cases_arg = parser.add_mutually_exclusive_group()
    cases_arg.add_argument("--sample", type=Path)
    cases_arg.add_argument("--sizes", default="50,300,1500")
    parser.add_argument("--widths", default="1280,1900")
    parser.add_argument("--looks", default=",".join(LOOKS))
    args = parser.parse_args()
    widths = [int(w) for w in args.widths.split(",")]
    looks = args.looks.split(",")
    reference = json.loads(args.compare.read_text(encoding="utf8")) if args.compare else {}
    actual, errors = {}, []
    with TemporaryDirectory() as tmp, sync_playwright() as pw:
        work = Path(tmp).resolve()
        browser = pw.chromium.launch()
        cases = json.loads(args.sample.read_text(encoding="utf8")) if args.sample else [int(v) for v in args.sizes.split(",")]
        for size in ([0] if args.sample else cases):
            root = args.root or work / str(size)
            paths = cases if args.sample else [fixture(root, size)]
            with server(args.app.resolve(), root.resolve(), work / str(size)) as url:
                page = editor(browser, url, widths[0])
                for index, path in enumerate(paths, 1):
                    key = str(size or index)
                    try:
                        actual[key] = dict(capture(page, path, widths, looks, not args.sample))
                        if args.compare and actual[key] != reference.get(key):
                            diff = [k for k, v in actual[key].items() if reference.get(key, {}).get(k) != v]
                            print("DIFF", key, diff, flush=True)
                            if not args.sample:
                                print("ACTUAL", key, json.dumps(actual[key], sort_keys=True), flush=True)
                            errors.append(key)
                    except Exception as exc:
                        print("FAIL", key, str(exc).splitlines()[0], flush=True)
                        errors.append(key)
                        page.close()
                        page = editor(browser, url, widths[0])
                    if args.write:
                        args.write.write_text(json.dumps(actual), encoding="utf8")
                    if index % 10 == 0 or size:
                        print("CHECK", len(actual), sum(map(len, actual.values())), len(errors), flush=True)
                page.close()
        browser.close()
    if errors or len(actual) != len(cases) or (args.compare and actual != reference):
        raise SystemExit("Сверка не прошла")
    print("OK", len(actual), sum(map(len, actual.values())))


if __name__ == "__main__":
    main()
