// node ci/import-form-preview.mjs <checkout>/packages/1c-preview-core
// Browser-only MIT renderer, upstream snapshot 675299c5d46e2dd667467e0023b395b6b9c100c7.
import { readFileSync, mkdirSync, writeFileSync } from "node:fs";
import { join, resolve } from "node:path";
import { pathToFileURL } from "node:url";
import { transformSync } from "esbuild";

const source = process.argv[2];
const output = new URL("../ZCode/packages/desktop/one-c/web/formCore/", import.meta.url);
const read = name => readFileSync(join(source, name), "utf8").replaceAll("\r\n", "\n");
const browser = name => read("browser/" + name);
const manifest = JSON.parse(read("assets.manifest.json"));
// The desktop adapters consult the property types and defaults during measurement.
// Keep this a required dependency even though the upstream public viewer can
// start without the generated schema. XML serialization order belongs to the editor.
await import(pathToFileURL(resolve(source, "browser/form-item-properties.js")).href);
const kinds = {};
for (const [key, {props}] of Object.entries(globalThis.FormItemProperties.kinds)) {
  kinds[key] = { props: Object.fromEntries(Object.entries(props).map(([name, p]) =>
    [name, { kind: p.kind, type: p.type, default: p.default }])) };
}
if (!kinds.InputField?.props.Width || !kinds.UsualGroup?.props.Group)
  throw Error("Incomplete form-item-properties.js");
const modules = manifest.scripts.filter(name => name.startsWith("layout-") ||
  ["xml-util.js", "form-context.js", "providers.js", "edt-form-converter.js", "edt-metadata-converter.js",
    "bsl-form-analysis.js", "form-preview.js", "form-scene.js", "form-chart-pictures.js"].includes(name));
const notice = "/*! 1c-preview-core + CDT 41, MIT. See ../dcs/LICENSE-preview-core.txt and ../dcs/LICENSE-CDT.txt. */";
mkdirSync(output, { recursive: true });
// The overlap pass clips each pair to its ancestors and checks page ancestry.
// Clipping cannot make disjoint rectangles overlap. Test the original bounds
// first, on every iteration, including after the engine has moved a field.
// Match the bundled loop by structure so renamed local variables are harmless.
function skipDisjointPairs(code) {
  const loop = /(\w+)\.forEach\(function\((\w+),(\w+)\)\{for\(var \w+=0,(\w+)=0;\4<\3&&\w+<\1\.length\*2;\)\{/g;
  const matches = [...code.matchAll(loop)];
  const match = matches[0];
  if (matches.length !== 1 || !code.slice(match.index, match.index + 1200).includes("estimateSafety.overlap"))
    throw Error("Check the scene overlap pass");
  const [head, items, node, , i] = match;
  const a = `${items}[${i}].absoluteBounds`, b = `${node}.absoluteBounds`;
  const test = `{const ra=${a},rb=${b};if(ra.y+ra.height<=rb.y||rb.y+rb.height<=ra.y||ra.x+ra.width<=rb.x||rb.x+rb.width<=ra.x){${i}++;continue}}`;
  return code.replace(head, () => head + test);
}
function bundle(loader, code) {
  const result = transformSync(code, { loader, minify: true, target: "es2022", charset: "utf8", legalComments: "inline" });
  const updated = loader === "js" ? skipDisjointPairs(result.code) : result.code;
  writeFileSync(new URL("core.min." + loader, output), notice + "\n" + updated);
}

// Resolve only bundled BetterTools drawings. Keep the upstream fallback for unknown references.
const scripts = modules.map(browser).join("\n;\n")
  .replace(/function stdPictureUrl\(ref\) \{[^}]+\}/, "function stdPictureUrl(ref) { return root.standardPictureUrl?.(ref) || ''; }")
  .replace("var stdUrl = resource || isInterface85Context(ctx) ?", "var stdUrl = resource ?")
  .replace("&& !item._fpKeepTaskPicture", "&& !item._fpKeepTaskPicture && !stdPictureUrl(raw)")
  .replace("std.src = stdUrl;", "std.dataset.stdPicture = ref; std.src = stdUrl;")
  // Root object bars used to replace explicitly pictorial actions with text
  // after the layout had already reserved only the width of an icon.
  .replace("? normalizeRootCatalogActions(filtered)", "? filtered")
  .replace("|| rootTableGlyph;", "|| rootTableGlyph;\n        if (['picture', 'pictureandtext'].includes(representationOf(item))) forceText = false;")
  // The viewer emulates missing resources in older clients. Our editor has them in both layout realms.
  .replace(/function taxi83UnresolvedStdPicture\(ref\) \{[^}]+\}/, "function taxi83UnresolvedStdPicture(ref) { return false; }")
  .replace("picturePaint.paint === 'legacy-hidden'", "picturePaint.paint === 'legacy-hidden' && !stdPictureUrl(actualRef)")
  .replace("item._fpUnpaintedPicture && !hyperlink", "item._fpUnpaintedPicture && !hyperlink && !stdPictureUrl(actualRef)")
  .replace("ctx && commonPictureResource(pictureRef, ctx)", "ctx && (commonPictureResource(pictureRef, ctx) || stdPictureUrl(pictureRef))")
  .replace(/if \(fallbackName === 'data-history' && !isInterface85Context\(ctx\)\) \{[^}]+\}/, "")
  // A hidden editor tab has no viewport. Keep the last real measurements.
  .replace("var fittedHeight = body.clientHeight;", "var fittedHeight = body.clientHeight, suspended = false;")
  .replace("if (!body.isConnected) return;\n        if (body.clientWidth === fittedWidth",
    `if (!body.isConnected || !body.clientWidth || !body.clientHeight) { suspended = true; return; }
        if (suspended) {
            suspended = false;
            // On resume the body's transient size includes the old scrollbar gutters.
            // The outer observer handles any actual change to the model's viewport.
            if (body.parentNode.dataset.fpLayoutPath === 'model') {
                fittedWidth = body.clientWidth;
                fittedHeight = body.clientHeight;
                return;
            }
        }
        if (body.clientWidth === fittedWidth`)
  .replace("if (container.clientWidth === size.width &&", "if (!container.clientWidth || !container.clientHeight) return; if (container.clientWidth === size.width &&")
  // Share the renderer's picture decoder and platform detection with the layout worker.
  .replace("root.LayoutModel = { layout:", "root.LayoutModel = { pictureResource, pictureVariantsNow, pictureVariantsLater, layout:")
  // Build controls while the worker measures them. Start resize and font
  // observers only after the worker has supplied the initial placement.
  .replace("tolerateResidualOverflow(body); observeFormViewport(body);", `
        if (options.preparePlacement) {
            var ready = options.preparePlacement;
            delete options.preparePlacement;
            ready(function (measured) { options.madeLayout = measured; placeControls(); });
        } else placeControls();
        function placeControls() {
        tolerateResidualOverflow(body); observeFormViewport(body);`)
  .replace("if (!modelProjection && !interface85) paintGdiText(body);",
    "if (!modelProjection && !interface85) paintGdiText(body); }")
  // Layout uses the whole model. Build the controls inside a hidden panel only
  // when the user opens it. Retain the shell for the scene and the tab list.
  .replace(`renderPreview(page.childItems, panel, ctx, page, inheritedPictureFallback);
            applyPageTooltip(panel, page);`, `
            panel.classList.add('fp-mockup');
            panel._fpFill = function () {
                renderPreview(page.childItems, panel, ctx, page, inheritedPictureFallback);
                applyPageTooltip(panel, page);
                if (panel.isConnected) paintNativeGridScrollbars85(panel);
                delete panel._fpFill;
            };
            if (shown) panel._fpFill();`)
  .replace("if (!target) return false;\n    panels.forEach", `if (!target) return false;
    target._fpFill?.();
    panels.forEach`)
  .replace("renderPreview(item.childItems, box, ctx, item, ordinaryPictureFallback);", `
            if (control._collapseTitleBtn?.getAttribute('aria-expanded') === 'false') {
                control._fpFill = function () {
                    renderPreview(item.childItems, box, ctx, item, ordinaryPictureFallback);
                    paintNativeGridScrollbars85(box);
                    delete control._fpFill;
                };
            } else renderPreview(item.childItems, box, ctx, item, ordinaryPictureFallback);`)
  .replace("group.classList.toggle('fp-collapsed', collapsed);", `
        if (!collapsed) wrap._fpFill?.();
        group.classList.toggle('fp-collapsed', collapsed);`)
  // Do not flush style and layout between two neighbouring labels.
  .replace("function applyGdiTextAdvances(root) {", "function applyGdiTextAdvances(root) { var advances = [];")
  .replace(`node.style.letterSpacing = extra.toFixed(3) + 'px';
        if (lineBoxes(range).length !== lines.length) node.style.letterSpacing = '';
        else spaced.push(node);
    }`, `advances.push([node, range, lines.length, extra.toFixed(3) + 'px']);
    }
    for (const [el,,, spacing] of advances) el.style.letterSpacing = spacing;
    const reset = [];
    for (const [el, box, count] of advances)
        (lineBoxes(box).length === count ? spaced : reset).push(el);
    for (const el of reset) el.style.letterSpacing = '';`)
  // An inspector edit changes the form XML, usually none of the referenced
  // metadata. Retain only the previous batch, with a fresh copy for transforms.
  .replace("function parseRefMetas(map) {", `
    let referenceCache = new Map();
    function parseRefMetas(map) {
        const previous = referenceCache;
        referenceCache = new Map();`)
  .replace("var parsed = parseObjectMeta(map[key]);", `
        const xml = map[key];
        const parsed = previous.has(xml) ? structuredClone(previous.get(xml)) : parseObjectMeta(xml);
        referenceCache.set(xml, previous.has(xml) ? previous.get(xml) : structuredClone(parsed));`)
  // Late ZIPs and fonts can also request a render inside the renderer.
  .replace("function render(model, container, options) {\n    options = options || {};\n    if (container._fpCtx",
    `function render(model, container, options) {
        const restore = options?.preserveScroll?.();
        renderContent(model, container, options);
        if (restore) restore();
    }
    function renderContent(model, container, options) {
    options = options || {};
    if (container._fpCtx`)
  // Replace just the prepared scene when the controls themselves have not changed.
  .replace("return function stop() {\n        observer.disconnect();", "function stop() {\n        observer.disconnect();")
  .replace("place(host, null, true);\n    };", `place(host, null, true);
    }
    stop.update = function (next) {
        if (pending) cancelAnimationFrame(pending);
        prepared = host._sceneScenePrepared = next;
        run();
    };
    return stop;`)
  .replace("container._fpLayoutModelStop = function () { keepStop(); if (watch) watch.disconnect(); };", `
    container._fpLayoutModelStop = function () { keepStop(); if (watch) watch.disconnect(); };
    container._fpLayoutModelStop.update = function (next) {
        container._fpLayoutModelResult = container._fpLayoutModelMade.result = next;
        container._fpLayoutModelPlacement = next.placement;
        keepStop.update(geometry.prepare(clientScene(next.scene, profile)));
        parser.fitTableColumns(container, null);
        parser.fitPageTabs(container);
    };`)
  // Keep tabs and collapsed groups across editor switches without retaining removed iframes.
  .replace("root.FormPreview = {", `root.FormPreview = {
    isInterface85Mode, isPlatform85Model,
    bindViewState: function (state) {
        activePageIdByPagesKey = state.pages;
        collapsedGroupByKey = state.groups;
    },`);
if (!scripts.includes("function placeControls()") || !scripts.includes("paintGdiText(body); }") ||
    !scripts.includes("target._fpFill?.()") || !scripts.includes("wrap._fpFill?.()") ||
    !scripts.includes("delete panel._fpFill") || !scripts.includes("delete control._fpFill") ||
    !scripts.includes("advances.push([node, range") || !scripts.includes("var advances = [];") ||
    scripts.includes("return 'std-pictures/'") || scripts.includes("platform-data-history.png") ||
    scripts.includes("normalizeRootCatalogActions(filtered)") || !scripts.includes("includes(representationOf(item))) forceText = false") ||
    !scripts.includes("!stdPictureUrl(raw)") || !scripts.includes("root.standardPictureUrl") || !scripts.includes("std.dataset.stdPicture") ||
    scripts.includes("resource || isInterface85Context(ctx) ? '' : stdPictureUrl(ref)") ||
    !scripts.includes("bindViewState:") || !scripts.includes("{ pictureResource, pictureVariantsNow") ||
    !scripts.includes("referenceCache.set(") || !scripts.includes("options?.preserveScroll") || !scripts.includes("suspended = true") ||
    !scripts.includes("stop.update =") || !scripts.includes("keepStop.update(") ||
    !scripts.includes("return; if (container.clientWidth === size.width") || !modules.includes("layout-model.js"))
  throw Error("Check the upstream manifest and the standard picture fallback");
bundle("js", "window.FormItemProperties = " + JSON.stringify({kinds}) + ";\n" +
  scripts + "\n;window.formIcons = " + JSON.stringify(browser("icons.svg")) + ";");
bundle("css", ["viewer.css", "form-preview-85.css"].map(browser).join("\n")
  .replaceAll('url("std-pictures/Nayti.png")', "none"));
console.log("Imported", modules.length, "browser modules and", Object.keys(kinds).length, "form element types");
