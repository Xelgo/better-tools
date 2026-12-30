// The renderer owns its CSS, DOM and layout state. BetterTools owns all edits and XML serialization.
window.formCoreBridge = (() => {
  const viewStates = new WeakMap();
  const shell = `<!doctype html><html lang="ru"><head><meta charset="utf-8">
    <meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src data: blob:; font-src data:">
    <link rel="stylesheet" href="formCore/core.min.css">
    <style>
      #form-preview { display:flex; width:100%; height:100% }
      .fp-scene-viewport, .fp-body { overflow-anchor:none }
      .fp-commandbar[data-loading]::after {
        content:attr(data-loading); position:absolute; left:var(--commands-left); top:var(--commands-top);
        transform:translateY(-50%); pointer-events:none; white-space:nowrap
      }
      .fp-commandbar > :is(.pendingCommand, .pendingCommand ~ *) {visibility:hidden}
      .noCommand {opacity:.65}
      img.singlePixel {object-fit: none !important}
      /* Disabled preview widgets swallow clicks. Hit their selectable wrapper instead. */
      [data-control] :is(button, input, select, textarea):disabled {pointer-events:none}
      [data-control]:hover:not(.controlSelected):not(:has([data-control]:hover)) {outline:1px dotted #5391c4;outline-offset:-1px}
      [data-control].controlSelected {outline:2px solid #2879c9;outline-offset:-2px}
      /* 绝对定位的输入框会盖住父元素的内侧轮廓。在字段内容上方绘制同一轮廓，不拦截点击和拖动。 */
      .fp-item[data-tag$="Field"].controlSelected {position:relative}
      .fp-item[data-tag$="Field"].controlSelected::after {
        content:"";position:absolute;inset:0;z-index:1;pointer-events:none;
        outline:inherit;outline-offset:inherit
      }
      [data-form-drop=inside] {outline:2px dashed #2879c9}
      [data-form-drop=before] {box-shadow:inset 0 3px #2879c9}
      [data-form-drop=after] {box-shadow:inset 0 -3px #2879c9}
      [data-form-drop=left] {box-shadow:inset 3px 0 #2879c9}
      [data-form-drop=right] {box-shadow:inset -3px 0 #2879c9}
    </style>
    <script src="formCore/core.min.js"></script></head><body><div id="form-preview"></div></body></html>`;

  // Сверка расширения не должна читать choices у каждого поля. Сравниваем общий
  // список один раз и учитываем исключение даже у уже открытых в палитре полей.
  const compactLinks = new WeakMap();
  function nodeSnapshot(nodes) {
    const compact = compactLinks.get(nodes);
    if (!compact) return JSON.stringify(nodes);
    function property(p) {
      const choices = compact.choices.get(p);
      if (!choices) return p;
      return Object.fromEntries(Object.keys(p).map(key => [key, key === "choices" ? choices : p[key]]));
    }
    return JSON.stringify([compact.targets, nodes.map(n => ({ ...n, props: n.props.map(property) }))]);
  }

  function headers(path) {
    return path?.endsWith("/Ext/Form.xml") ? {"X-Better-Tools-Form": "compact-v1"} : {};
  }

  function expand(doc) {
    const rows = expandRows(doc);
    while (!rows.next().done) { /* Legacy callers need the entire document synchronously. */ }
  }

  function* expandRows(doc) {
    const { propertyTemplates, linkTargets } = doc;
    const choices = doc.baseFormAttributes && linkTargets ? new Map() : null;
    for (const node of doc.nodes) {
      const { id, props } = node;
      for (let i = 0; i < props.length; i++) {
        const entry = props[i];
        if (typeof entry === "number") {
          const template = propertyTemplates[entry];
          props[i] = { ...template, id: id + template.id };
        } else if (entry.key === "TypeLink" && Array.isArray(entry.choices)) {
          choices?.set(entry, entry.choices);
          const [empty, exclude] = entry.choices;
          // Полный список нужен при показе свойств выбранного поля.
          Object.defineProperty(entry, "choices", {
            enumerable: true, configurable: true,
            get() {
              const value = Object.fromEntries([["", empty], ...linkTargets.filter(k => k !== exclude).map(k => [k, k])]);
              Object.defineProperty(this, "choices", { value, writable: true, enumerable: true, configurable: true });
              return value;
            },
          });
        }
      }
      yield node;
    }
    if (choices?.size) compactLinks.set(doc.nodes, { targets: linkTargets, choices });
    delete doc.linkTargets;
    delete doc.propertyTemplates;
  }

  function pictures(layout, source) {
    const result = Object.create(null);
    for (const [key, value] of Object.entries(layout.pictures || {})) {
      const match = /^data:([^;,]+);base64,/.exec(value);
      const ref = source.inline?.[key] || key.replace(/^CommonPicture\./, "").replace(/^\d+:/, "@id:");
      if (match) result[ref] = { mime: match[1], data: value.slice(match[0].length) };
    }
    return result;
  }

  // A minimal extension omits the inherited controls entirely. Merge only in
  // a temporary DOM, letting the core resolve attributes and commands itself.
  function withInheritedControls(xml, base) {
    const parse = text => new DOMParser().parseFromString(text, "application/xml").documentElement;
    const form = parse(xml);
    const child = (parent, tag) => Array.from(parent.children).find(node => node.localName === tag);
    function merge(target, original) {
      for (const item of original.children) {
        const tag = item.localName;
        if (["BaseForm", "Events", "Commands", "Attributes"].includes(tag)) continue;
        let own = child(target, tag);
        if (tag === "ChildItems" || tag === "AutoCommandBar") {
          if (!own) {
            own = item.cloneNode(false);
            target.append(own);
          }
          if (tag === "AutoCommandBar") merge(own, item);
          else {
            const list = item.cloneNode(true);
            for (const control of list.querySelectorAll("[id]")) control.id = "source-" + control.id;
            own.prepend(...list.children);
          }
        } else if (!own) target.append(item.cloneNode(true));
      }
    }
    merge(form, parse(base));
    return new XMLSerializer().serializeToString(form);
  }

  // XML ids survive a reorder. The inspector uses paths into the uncommitted document instead.
  function index(t, model, doc = t.doc, prior) {
    const refs = new Map(), ids = new Map(), names = new Map(), unbound = new Set();
    function visit(node) {
      if (!node) return;
      if (node.name && node.ref) names.set(node.name, node.ref);
      for (const child of [...node.children || [], ...node.bar || []]) visit(child);
    }
    visit(doc.layout);
    if (doc.firstView) for (const [name, ref] of Object.entries(doc.layout.parts)) names.set(name, ref);
    const commands = new Map(model.commands.map(cmd => ["Form.Command." + cmd.name, cmd.properties]));
    for (const node of doc.nodes || []) {
      if (node.kind.endsWith("Addition") || node.kind === "AutoCommandBar") names.set(node.name, node.id);
    }
    const inputs = new Map();
    function connect(item, table = false) {
      if (!item) return;
      const ref = names.get(item.name);
      if (ref && item.id != null) {
        if (item.tag === "InputField" && !table && item.authoredProperties) {
          const width = t.byId?.get(ref)?.props.find(p => p.key === "Width");
          if (width) inputs.set(width.id, item);
        }
        refs.set(String(item.id), ref);
        ids.set(ref, String(item.id));
        // The viewer omits unbound fields. Keep newly inserted controls selectable
        // in the designer without persisting a binding in the form XML.
        if (item.tag.endsWith("Field") && !item.properties.DataPath && !item.childItems?.length)
          item.properties.DataPath = item.name;
        // The renderer skips unsized Taxi decorations, including on reopen.
        if (item.tag === "PictureDecoration" && standardPictures.resolve(item.properties.Picture) && !item.properties.PictureSize)
          item.properties.PictureSize = "RealSize";
        if (item.tag === "Button" && !item.properties.Picture) {
          const command = commands.get(item.properties.CommandName);
          if (command?.Picture) item.properties.Picture = command.Picture;
        }
        if (item.tag === "Button" && item.properties.CommandName === "0" && (!item.properties.Title || prior?.unbound.has(ref))) {
          item.properties.Title = item.name;
          unbound.add(ref);
        }
      }
      for (const child of item.childItems || []) connect(child, table || item.tag === "Table");
      connect(item.autoCommandBar);
      connect(item.searchStringAddition);
      connect(item.searchControlAddition);
      connect(item.viewStatusAddition);
    }
    connect(model.autoCommandBar);
    for (const item of model.childItemsRoot) connect(item);
    return { refs, ids, names, unbound, inputs };
  }

  function mark(frame) {
    const { root, t, map } = frame;
    if (!map) return;
    map.controls = new Map();
    for (const el of root.querySelectorAll("[data-id],[data-page-source-name]")) {
      const ref = map.names.get(el.dataset.pageSourceName) || map.refs.get(el.dataset.id);
      if (!ref) continue;
      if (!map.controls.has(ref)) map.controls.set(ref, []);
      map.controls.get(ref).push(el);
      if (el.dataset.control !== ref) el.dataset.control = ref;
      el.classList.toggle("noCommand", map.unbound.has(ref));
      const drag = !!t.byId?.get(ref)?.orderGroup;
      if (el.getAttribute("draggable") !== String(drag)) el.draggable = drag;
      el.classList.toggle("controlSelected", ref === t.ref || !!t.multi?.has(ref));
    }
    map.selected = new Set([t.ref, ...t.multi || []]);
  }

  // Only virtual paths are exposed to the shared resolver. The server checks
  // every file against the project of the open document, including extensions.
  function resolver(frame, t, doc) {
    const batch = async (files, exists, limit, filter) => {
      if (!frame.isConnected) return files.map(() => null);
      const cached = filter === "md-links" && !exists && frame.bases
        ? await frame.bases.links(files, limit) : null;
      if (!frame.isConnected || active !== t) return files.map(() => null);
      let items = cached;
      if (!items) {
        const result = await metadataTools.post("preview", {
          path: t.path, formContext: { files, exists, limit, filter, commandStamps: io.commandStamps },
        }, null, t.opening?.signal);
        items = result.items;
        if (result.stamps) io.record(files, result);
      }
      return items.map(item => {
        if (exists || item == null) return item;
        if (Uint8Array.fromBase64) return Uint8Array.fromBase64(item);
        const bytes = atob(item);
        const result = new Uint8Array(bytes.length);
        for (let i = 0; i < bytes.length; i++) result[i] = bytes.charCodeAt(i);
        return result;
      });
    };
    const io = {
      existsMany: files => batch(files, true),
      readMany: (files, limit, filter) => batch(files, false, limit, filter),
      exists: async file => (await batch([file], true))[0],
      readBytes: async (file, limit) => (await batch([file], false, limit))[0],
    };
    if (doc.commandCache) frame.commands?.install(io, frame);
    return frame.parser.FormContext.createResolver(io);
  }

  // Keep the XML parser warm across openings. Each preview still owns its
  // resolver, model, DOM, event handlers and view state.
  let parser;
  function parserView(frame) {
    return parser?.contentWindow?.PreviewProviders ? parser.contentWindow : frame.contentWindow;
  }

  // На медленной машине расчёт занимал до 10,4 с. Оставляем запас для больших форм.
  const layoutLimit = 60_000;
  let worker, job, sequence = 0;

  function stopWorker() {
    worker?.terminate();
    worker = null;
  }

  function release(frame) {
    cancel(frame);
    if (job?.frame === frame) {
      // terminate() не завершает Promise. Снимаем ожидание и у правок, стоящих за этим расчётом.
      job.reject(new DOMException("Form closed", "AbortError"));
      job = null;
      stopWorker();
    } else if (frame.number) worker?.postMessage({ forget: frame.number });
    frame.number = null;
  }

  function leave(t) {
    t.opening?.abort();
    t.panelWork?.abort();
    const frame = $("preview").firstElementChild;
    if (frame?.t === t) release(frame);
  }

  function connect(frame) {
    const doc = frame.contentDocument;
    const view = frame.contentWindow;
    if (!view.FormPreview || !view.LayoutModel) throw Error("1c-preview-core");
    doc.body.insertAdjacentHTML("afterbegin", view.formIcons);
    frame.root = doc.getElementById("form-preview");
    view.addEventListener("pagehide", () => release(frame), { once: true });
    view.standardPictureUrl = standardPictures.url;
    // Клавиши полей формы исправляются до того, как их прочитает страница и движок.
    keyLayout.install(view);
    frame.api = view.FormPreview;
    const observer = new MutationObserver(() => mark(frame));
    observer.observe(frame.root, { childList: true, subtree: true });
    formDrag.connectPreview(doc);
    // Оставляем место под значок, но точку 1×1 рисуем в исходном размере.
    doc.addEventListener("load", ({ target }) => {
      if (target.matches?.('[data-tag="Button"] img.fp-btn-icon'))
        target.classList.toggle("singlePixel", target.naturalWidth === 1 && target.naturalHeight === 1);
    }, true);
    doc.addEventListener("contextmenu", event => {
      if (!frame.t.ready) return event.preventDefault();
      const rect = frame.getBoundingClientRect();
      formRemoval.context({
        target: event.target, currentTarget: $("preview"), preventDefault: () => event.preventDefault(),
        clientX: rect.left + event.clientX, clientY: rect.top + event.clientY,
      });
    });
    doc.addEventListener("click", event => {
      if (event.target.closest("a")) event.preventDefault();
      frame.click = event;
      setTimeout(() => { if (frame.click === event) frame.click = null; }, 0);
    }, true);
    doc.addEventListener("keydown", event => {
      if (!frame.t.ready) {
        if (event.key === "F4" && !event.altKey && !event.ctrlKey && !event.metaKey) {
          event.preventDefault();
          $("panelToggle").click();
        } else if (event.key === "Delete" && !event.repeat && frame.t.ref) {
          event.preventDefault();
          const ref = frame.t.ref;
          formOpening.whenReady(frame.t, () => {
            if (frame.t.ref === ref) $("preview").dispatchEvent(new KeyboardEvent("keydown", event));
          });
        }
        return;
      }
      if (event.key === "Escape") return;
      if (event.key === "Delete" || event.ctrlKey || event.metaKey) {
        const forwarded = new KeyboardEvent("keydown", event);
        if (!$("preview").dispatchEvent(forwarded)) event.preventDefault();
      }
    });
    frame.highlightForm = (t, focus) => {
      if (t !== frame.t || !frame.map) return;
      if (focus) frame.api.highlight(frame.root, frame.map.ids.get(t.ref) || "");
      // Движок может открыть страницу при переходе из дерева. Учитываем и синхронную замену узлов.
      const map = frame.map;
      if (observer.takeRecords().length || !map.controls) return mark(frame);
      const next = new Set([t.ref, ...t.multi || []]);
      for (const ref of new Set([...map.selected, ...next])) {
        for (const el of map.controls.get(ref) || []) el.classList.toggle("controlSelected", next.has(ref));
      }
      map.selected = next;
    };
    // 固定内层视口，拖动时只改变外层裁剪范围。否则引擎的两个观察器会在每帧同步计算。
    frame.reflow = frame.api.reflow.bind(frame.api);
    frame.api.reflow = root => {
      const made = root?._fpLayoutModelMade;
      if (root === frame.root && root.dataset.fpLayoutPath === "model" &&
          made?.width === root.clientWidth && made.height === root.clientHeight) return;
      return frame.reflow(root);
    };
    frame.resizePreview = (width, height) => {
      frame.viewport = { width, height };
      scheduleResize(frame);
    };
    if (frame.clientWidth && frame.clientHeight) setViewport(frame, frame.clientWidth, frame.clientHeight);
  }

  function setViewport(frame, width, height) {
    frame.style.width = width + "px";
    frame.style.height = height + "px";
  }

  function scheduleResize(frame) {
    const size = frame.viewport;
    const pending = frame.resizeRequest;
    if (pending && pending.width === size?.width && pending.height === size.height && pending.drawn === frame.drawn) return;
    clearTimeout(frame.resizeTimer);
    frame.resizeRequest = null;
    if (!size?.width || !size.height || !frame.isConnected || frame.request) return;
    if (frame.style.width === size.width + "px" && frame.style.height === size.height + "px") return;
    if (!frame.drawn || !frame.t.ready) return;
    const request = { ...size, doc: frame.t.doc, drawn: frame.drawn, times: {}, resize: true };
    frame.resizeRequest = request;
    frame.resizeTimer = setTimeout(async () => {
      try {
        if (panelDock.resizing) await panelDock.resizing;
        if (!current(frame, request)) return;
        request.start = performance.now();
        await resizePreview(frame, request);
      } catch (error) {
        if (current(frame, request)) {
          console.warn("Form preview resize", error);
          paintFallbackForm(frame.t, false);
        }
      } finally {
        if (frame.resizeRequest === request) frame.resizeRequest = null;
      }
    }, 160);
  }

  async function resizePreview(frame, request) {
    const { root, drawn } = frame;
    const { width, height } = request;
    const output = drawn && await measure(frame, request, drawn.model);
    if (!current(frame, request)) return;
    const start = performance.now();
    const restore = preserveScroll(frame);
    setViewport(frame, width, height);
    const made = root._fpLayoutModelMade;
    // 接管画布的尺寸观察，避免引擎再次计算。页签切换时复用同一尺寸的结果。
    root._fpCtx?.root?._fpResizeObserver?.disconnect();
    if (output && made?.model === drawn.model && root.clientWidth === width && root.clientHeight === height) {
      Object.assign(made, { width, height, result: output });
      request.times.background = true;
    }
    if (request.times.background && output.complete && output.scene.nodes.length > 1 &&
        root._fpLayoutModelStop?.update) {
      root._fpLayoutModelStop.update(output);
    } else if (drawn) {
      frame.reflow(root);
    }
    // 这里只改变视口。保留 drawn 的文档、草稿和模型，供下次局部更新复用。
    restore();
    request.times.applyMs = performance.now() - start;
    record(request, "resize");
  }

  function create(t) {
    const frame = document.createElement("iframe");
    frame.className = "formCore";
    frame.title = t.n.label;
    frame.t = t;
    frame.ready = new Promise((resolve, reject) => {
      frame.onload = () => {
        try { connect(frame); resolve(); }
        catch (error) { reject(error); }
      };
    });
    frame.srcdoc = shell;
    $("preview").replaceChildren(frame);
    return frame;
  }

  const traces = [];
  function record(request, path) {
    const entry = { path, nodes: request.doc.nodes?.length || 0, ...request.times, totalMs: performance.now() - request.start };
    for (const key in entry) if (typeof entry[key] === "number") entry[key] = Math.round(entry[key] * 10) / 10;
    traces.push(entry);
    if (traces.length > 100) traces.shift();
    performance.measure("form.preview." + path, { start: request.start, detail: entry });
    performance.clearMeasures("form.preview." + path);
  }

  function current(frame, request) {
    if (!frame.isConnected || active !== frame.t) return false;
    if (!request.resize) return frame.request === request;
    return frame.resizeRequest === request && frame.t.mode === "form" && frame.drawn === request.drawn &&
      !frame.request && reusable(frame.t);
  }

  // Окно держит один движок. Пока он занят, из ожидающих правок остаётся только текущая.
  async function measure(frame, request, model, edits) {
    const { root } = frame;
    if (job && job.frame !== frame) release(job.frame);
    while (job) {
      await job.promise.catch(() => {});
      if (!current(frame, request)) return;
    }
    if (frame.noWorker) return;
    const width = request.resize ? request.width : root.clientWidth;
    const height = request.resize ? request.height : root.clientHeight;
    if (!width || !height) return;
    const start = performance.now();
    const task = { frame, ...Promise.withResolvers() };
    job = task;
    const timer = setTimeout(() => task.reject(Error("Layout timeout")), layoutLimit);
    try {
      worker ||= new Worker(new URL("formCoreWorker.js", document.baseURI));
      const commonPictures = Object.fromEntries(Object.entries(model.commonPictures || {}).map(
        ([key, value]) => [key, value && { mime: value.mime, data: value.data }]));
      worker.onmessage = ({ data }) => data.error ? task.reject(Error(data.error)) : task.resolve(data);
      worker.onerror = event => task.reject(Error(event.message));
      worker.onmessageerror = () => task.reject(Error("Layout message"));
      frame.number ??= ++sequence;
      // Structured cloning preserves each edit's reference into model.
      worker.postMessage({ owner: frame.number, width, height, opening: !!request.doc.firstView, model: { ...model, commonPictures }, edits });
      const { result, layoutMs, picturesMs, reused } = await task.promise;
      if (reused) request.times.reused = true;
      Object.assign(request.times, { layoutMs, picturesMs, workerMs: performance.now() - start });
      if (current(frame, request)) {
        if (request.resize || (width === root.clientWidth && height === root.clientHeight)) return result;
        request.times.resized = true;
      }
    } catch (error) {
      if (job !== task) return;
      console.warn("Form layout worker", error);
      frame.noWorker = true;
      stopWorker();
    } finally {
      clearTimeout(timer);
      if (job === task) {
        if (worker) worker.onmessage = worker.onerror = worker.onmessageerror = null;
        job = null;
      }
    }
  }

  function scrollPorts(frame) {
    const nodes = new Map([["root", frame.root], ["document", frame.contentDocument.scrollingElement]]);
    for (const el of frame.root.querySelectorAll(".fp-body,[data-fp-scene-viewport],[role=tabpanel]")) {
      const name = el.dataset.fpSceneViewport;
      if (name != null) nodes.set("scene:" + name, el);
      else if (el.classList.contains("fp-body")) nodes.set("body", el);
      else nodes.set("panel:" + (el.dataset.id ?? el.dataset.name ?? el.id), el);
    }
    return nodes;
  }

  function preserveScroll(frame) {
    const positions = [];
    for (const [key, node] of scrollPorts(frame))
      if (node && (node.scrollLeft || node.scrollTop)) positions.push([key, node.scrollLeft, node.scrollTop]);
    return () => {
      if (!positions.length) return;
      const ports = scrollPorts(frame);
      for (const [key, x, y] of positions) ports.get(key)?.scrollTo(x, y);
    };
  }

  // A width-only draft of a regular input changes geometry but neither the
  // form context nor its DOM. Leave table columns and inherited sizing to XML.
  function widthEdits(frame, request) {
    const prev = frame.drawn;
    if (!prev || request.doc !== prev.doc || request.settings !== prev.settings ||
        frame.root.dataset.fpLayoutPath !== "model" || request.doc.extensionForm?.minimal) return;
    const keys = new Set([...Object.keys(prev.changes), ...Object.keys(request.changes)]);
    const diff = [...keys].filter(k => prev.changes[k] !== request.changes[k]);
    const edits = [];
    for (const id of diff) {
      const prop = frame.t.props.get(id), item = frame.map.inputs.get(id);
      if (prop?.key !== "Width" || prop.kind !== "number" || !item || item.properties.MaxWidth) return;
      const value = request.changes[id] ?? prop.value;
      if (!/^[1-9]\d{0,3}$/.test(value)) return;
      edits.push({ item, value });
    }
    return edits.length ? edits : null;
  }

  async function resizeFields(frame, request, edits) {
    const { model } = frame.drawn;
    const output = await measure(frame, request, model, edits);
    if (!current(frame, request)) return true;
    if (!output?.complete || output.scene.nodes.length < 2 || !frame.root._fpLayoutModelStop?.update) return false;
    const start = performance.now();
    const restore = preserveScroll(frame);
    for (const { item, value } of edits) item.properties.Width = item.authoredProperties.Width = value;
    // 调整字段宽度后也要更新当前尺寸的缓存，否则切换页面会恢复旧布局。
    const made = frame.root._fpLayoutModelMade;
    if (made?.model === model) Object.assign(made, {
      width: frame.root.clientWidth, height: frame.root.clientHeight, result: output,
    });
    frame.root._fpLayoutModelStop.update(output);
    restore();
    if (request.focus) frame.highlightForm(frame.t, true);
    request.times.background = true;
    request.times.applyMs = performance.now() - start;
    frame.drawn = { ...request, model };
    record(request, "width");
    return true;
  }

  async function render(frame, t, request) {
    const { formPreview: source, layout } = request.doc;
    const edits = widthEdits(frame, request);
    if (edits && await resizeFields(frame, request, edits)) return;
    if (!current(frame, request)) return;
    const draft = t.removed?.length || Object.keys(t.changes).length || Object.keys(t.orders).length;
    if (draft) request.controller = new AbortController();
    const early = request.doc.firstView && parser?.contentWindow?.PreviewProviders;
    const [, data] = await Promise.all([early ? null : frame.ready, draft ? metadataTools.post("preview", {
      path: t.path, revision: t.revision, structure: t.structure, changes: t.changes,
      orders: t.orders, removed: t.removed, renderDraft: true, ownerDraft: formElementsDraft.ownerDraft(t),
    }, null, request.controller.signal) : source]);
    // 分开属性面板的首次绘制和自动命令的模型解析，让窗口先处理输入。
    if (frame.drawn?.prepared && !draft) await formOpening.nextFrame();
    if (!current(frame, request)) return;
    const loaded = performance.now();
    frame.parser ||= parserView(frame);
    const providers = frame.parser.PreviewProviders;
    const xml = source.base && request.doc.extensionForm?.minimal ? withInheritedControls(data.xml, source.base) : data.xml;
    if (!frame.resolver) frame.resolver = resolver(frame, t, request.doc);
    if (frame.xml !== xml) {
      if (request.doc.firstView) {
        if (request.doc.basesReady && frame.commands?.verified) {
          frame.context = frame.complete = frame.resolver.resolve(source.file, xml);
        } else {
          const first = Promise.withResolvers();
          frame.complete = frame.resolver.resolve(source.file, xml, first.resolve);
          frame.context = Promise.race([first.promise, frame.complete]);
        }
      } else frame.context = frame.resolver.resolve(source.file, xml);
      frame.xml = xml;
    }
    const [context] = await Promise.all([frame.context, frame.ready]);
    const api = frame.api;
    if (!current(frame, request)) return;
    // The initial context is ready. Overlap the inspector with parsing and layout.
    request.prepared?.();
    const resolved = performance.now();
    if (!viewStates.has(t)) viewStates.set(t, { pages: Object.create(null), groups: Object.create(null) });
    api.bindViewState(viewStates.get(t));
    const { look } = request;
    const {model, error} = providers.parse(providers.byId("form"), xml, {
      ...context,
      objectMeta: context.objectMeta || source.owner,
      baseForm: source.base || context.baseForm,
      commonPictures: { ...pictures(layout, source), ...context.commonPictures },
      interfaceMode: look === "taxi" ? "Taxi" : "Version85",
    });
    if (error) throw Error(error);
    // The renderer caches intrinsic dimensions and decoded ZIPs on each
    // resource. Replacing identical ones schedules another full render.
    const previous = frame.drawn;
    if (previous?.look === look) {
      for (const [key, picture] of Object.entries(model.commonPictures || {})) {
        const old = previous.model.commonPictures?.[key];
        if (old && old.mime === picture?.mime && old.data === picture?.data) model.commonPictures[key] = old;
      }
    }
    const map = index(t, model, request.doc);
    Object.assign(request.times, { draftMs: loaded - request.start, contextMs: resolved - loaded, parseMs: performance.now() - resolved });
    const output = await measure(frame, request, model);
    if (!current(frame, request)) return;
    request.times.background = !!output;
    const start = performance.now();
    frame.map = map;
    const restore = frame.drawn ? preserveScroll(frame) : null;
    const onSelect = item => {
      const ref = frame.map.names.get(item.name) || frame.map.refs.get(String(item.id));
      if (!ref || active !== t || !frame.isConnected) return;
      if (t.ready) selectItem(t, ref, false, true, frame.click);
      else {
        t.ref = ref;
        frame.highlightForm(t, false);
      }
    };
    const options = { theme85: look, windowTitle: source.title, onSelect, preserveScroll: () => preserveScroll(frame) };
    // Command bar observers and caption checks must see the final placement
    // in their first animation frame, even when the worker is busy.
    api.render(model, frame.root, { ...options, madeLayout: output });
    restore?.();
    frame.highlightForm(t, request.focus);
    request.times.domMs = performance.now() - start;
    frame.drawn = { ...request, model };
    record(request, request.doc.firstView ? "first" : "full");
  }

  function start(t) {
    const frame = create(t);
    // Load both copies of the renderer alongside the request for XML.
    frame.ready.catch(() => {}); // render awaits the same promise and handles errors
    try { worker ||= new Worker(new URL("formCoreWorker.js", document.baseURI)); }
    catch { frame.noWorker = true; }
    return frame;
  }

  // 全局命令可能将已显示的菜单移到另一组。保留原有高度，等分组完成再显示这部分。
  function waitForCommands(root, leading) {
    const bar = root.querySelector('[data-tag="AutoCommandBar"] .fp-commandbar');
    if (!bar || !leading) return;
    const pending = [...bar.children].find(el => !leading.includes(el.dataset.name));
    const bounds = bar.getBoundingClientRect();
    const parent = bar.offsetParent?.getBoundingClientRect() || bounds;
    const start = pending?.getBoundingClientRect().left || bar.lastElementChild?.getBoundingClientRect().right || bounds.left;
    bar.style.setProperty("--commands-left", start - parent.left + "px");
    bar.style.setProperty("--commands-top", bounds.top + bounds.height / 2 - parent.top + "px");
    bar.setAttribute("aria-busy", "true");
    bar.dataset.loading = tr("Загрузка…");
    pending?.classList.add("pendingCommand");
    return () => {
      delete bar.dataset.loading;
      bar.removeAttribute("aria-busy");
      bar.style.removeProperty("--commands-left");
      bar.style.removeProperty("--commands-top");
      pending?.classList.remove("pendingCommand");
    };
  }

  async function first(frame, doc, prepared, bases) {
    const t = frame.t;
    frame.bases = bases;
    const look = previewLook(doc.layout);
    const request = { doc, look, prepared, changes: {}, times: {}, start: performance.now() };
    frame.request = request;
    try {
      await render(frame, t, request);
      if (!current(frame, request)) return;
      if (frame.complete !== frame.context) frame.commandsReady = waitForCommands(frame.root, doc.layout.leadingButtons);
      notice("");
      // Let the first frame reach the screen before expanding the inspector data.
      await new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)));
      if (!current(frame, request)) return;
      if (!parser) {
        parser = document.createElement("iframe");
        parser.hidden = true;
        parser.srcdoc = shell;
        document.body.append(parser);
      }
      const initial = await frame.context;
      const complete = await frame.complete;
      frame.context = frame.complete;
      frame.commandsChanged = complete.commonCommands !== initial.commonCommands &&
        JSON.stringify(complete.commonCommands) !== JSON.stringify(initial.commonCommands);
      frame.firstPictures = initial.commonPictures;
      frame.finalPictures = complete.commonPictures;
    } catch (error) {
      if (current(frame, request)) {
        console.warn("Form preview", error);
        refreshContext(t);
        frame.commandsChanged = true;
      }
    } finally {
      frame.bases = frame.complete = null;
      prepared();
      if (frame.request === request) frame.request = null;
    }
  }

  function attach(t) {
    const frame = $("preview").firstElementChild;
    const drawn = frame?.t === t && frame.drawn;
    const before = drawn?.doc, doc = t.doc;
    if (!before?.firstView) return;
    if (before.revision !== doc.revision || before.stamp !== doc.stamp ||
        JSON.stringify(before.formPreview) !== JSON.stringify(doc.formPreview)) {
      t.ref = doc.nodes[0].id;
      release(frame);
      frame.remove();
      return;
    }
    t.firstPanels = true;
    drawn.doc = doc;
    // An automatic command can add its own picture. Keep the first page and
    // its selection until the renderer replaces the scene with scroll restored.
    const left = { ...pictures(before.layout, before.formPreview), ...frame.firstPictures };
    const right = { ...pictures(doc.layout, doc.formPreview), ...frame.finalPictures };
    const picturesChanged = Object.keys(left).length !== Object.keys(right).length ||
      Object.keys(left).some(k => left[k]?.data !== right[k]?.data || left[k]?.mime !== right[k]?.mime);
    delete frame.firstPictures;
    delete frame.finalPictures;
    drawn.settings = frame.commandsChanged || picturesChanged ? null : settingsOf(t, drawn.look);
    if (drawn.settings) frame.commandsReady?.();
    delete frame.commandsReady;
    drawn.key = "{}";
    frame.map = index(t, drawn.model, doc, frame.map);
    mark(frame);
  }

  function matches(state, doc, settings, key) {
    return state?.doc === doc && state.settings === settings && state.key === key;
  }

  function settingsOf(t, look) {
    return JSON.stringify([look, t.orders, t.removed, formElementsDraft.ownerDraft(t)]);
  }

  function reusable(t) {
    const frame = $("preview").firstElementChild;
    return !!t.doc && frame?.t === t && matches(frame.drawn, t.doc,
      settingsOf(t, previewLook(t.doc.layout)), JSON.stringify(t.changes));
  }

  const panelTimes = new WeakMap();
  function cancel(frame) {
    const pending = frame.request;
    frame.request = frame.resizeRequest = null;
    clearTimeout(frame.resizeTimer);
    pending?.controller?.abort();
  }

  function show(t, focus, look) {
    const pane = $("preview").firstElementChild;
    const frame = pane?.t === t ? pane : create(t);
    const settings = settingsOf(t, look);
    const key = JSON.stringify(t.changes);
    const times = panelTimes.get(t) || {};
    panelTimes.delete(t);
    const request = { doc: t.doc, changes: { ...t.changes }, settings, key, look, focus, start: performance.now(), times };
    if (matches(frame.drawn, t.doc, settings, key)) {
      if (frame.request) cancel(frame);
      frame.highlightForm(t, focus);
      scheduleResize(frame);
      record(request, "reuse");
      return true;
    }
    if (matches(frame.request, t.doc, settings, key)) {
      frame.request.focus ||= focus;
      return true;
    }
    cancel(frame);
    frame.request = request;
    render(frame, t, request).catch(error => {
      if (!current(frame, request)) return;
      console.warn("1c-preview-core", error);
      paintFallbackForm(t, focus);
    }).finally(() => {
      if (frame.request === request) {
        frame.request = null;
        scheduleResize(frame);
      }
    });
    return true;
  }
  function refreshContext(t) {
    const frame = $("preview").firstElementChild;
    if (frame?.t !== t) return;
    cancel(frame);
    frame.resolver = frame.context = frame.xml = null;
    if (frame.drawn) frame.drawn.settings = null;
  }
  function invalidate(t) {
    const frame = $("preview").firstElementChild;
    if (frame?.t === t) cancel(frame);
  }
  return { headers, expand, expandRows, nodeSnapshot, start, first, attach, show, refreshContext, invalidate, leave, reusable, panels: (t, times) => panelTimes.set(t, times), traces: () => traces.slice() };
})();
