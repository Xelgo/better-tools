// A first view has no editing rights. Only publish the maps after all properties arrive.
window.formOpening = (() => {
  function yieldInput() {
    if (window.scheduler?.yield) return window.scheduler.yield();
    return new Promise(done => setTimeout(done));
  }
  async function nextFrame() {
    await new Promise(done => requestAnimationFrame(done));
    await yieldInput();
  }

  // A single request supplies both the exact XML fragments used by FormContext
  // and the parsed references used by the editor. Keep it only for this opening.
  function bases(t, signal) {
    let pending;
    const snapshot = () => pending ??= metadataTools.post("preview", { path: t.path, formBases: true }, null, signal);
    async function links(files, limit) {
      const all = (await snapshot()).files;
      if (files.some(file => !Object.hasOwn(all, file))) return null;
      const cap = Math.min(64 * 1024 * 1024, limit || Infinity);
      return files.map(file => {
        const row = all[file];
        return row && row[0] <= cap ? row[1] : null;
      });
    }
    async function apply(doc) {
      const layout = doc.layout;
      if (!Object.hasOwn(layout, "pendingBases")) return;
      const {refs, base} = await snapshot();
      const targets = new Set(doc.formPreview.base ? refs.concat(base) : refs);
      layout.canCreateBasedOn = targets.has(layout.pendingBases);
      delete layout.pendingBases;
      for (const info of Object.values(layout.listSources))
        info.canCreateBasedOn = targets.has(info.kind + "." + info.source);
    }
    // Both consumers await the same promise, including any error.
    return { links, apply, prefetch: () => { snapshot().catch(() => {}); } };
  }

  // Each project has the same virtual root. Keep at most three catalogs per window.
  // A reused catalog becomes the freshest, so an overflow drops the one unused longest.
  const catalogs = new Map();
  function recall(project) {
    const saved = catalogs.get(project);
    if (!saved) return undefined;
    catalogs.delete(project);
    catalogs.set(project, saved);
    return saved;
  }
  function retain(project, entry) {
    // The caller already dropped the previous entry of this project.
    if (catalogs.size >= 3) catalogs.delete(catalogs.keys().next().value);
    catalogs.set(project, entry);
  }
  async function commands(t, project, saved, signal) {
    let current;
    if (saved) {
      const { files, stamps } = saved;
      const result = await metadataTools.post("preview", {
        path: t.path, formCommandStamps: files,
      }, null, signal).catch(() => null);
      signal.throwIfAborted();
      if (result?.items.length === files.length && result.items.every((stamp, i) => stamp === stamps[i])) {
        current = new Map(files.map((file, i) => [file, stamps[i]]));
      } else if (catalogs.get(project) === saved) {
        catalogs.delete(project);
      }
    }

    function install(io, frame) {
      const observed = new Map();
      io.record = (files, { items, stamps }) => {
        files.forEach((file, i) => {
          // A later read may fail (locked file) or see a different revision.
          // Only a confirmed absence can be reused as a negative result.
          const stamp = stamps[i];
          const consistent = !observed.has(file) || observed.get(file) === stamp;
          const failed = items[i] == null ? stamp !== "missing" : stamp === "missing";
          observed.set(file, failed || !consistent ? null : stamp);
        });
      };
      io.cacheGet = async (root, key) => {
        if (!key.startsWith("command-catalog:")) return null;
        // On a cold opening the renderer requests this catalog after the first view.
        frame.bases?.prefetch();
        if (current && saved.root === root && saved.key === key) return saved.value;
        io.commandStamps = true;
        return null;
      };
      io.statMany = files => files.map(file => current?.get(file));
      io.cachePut = (root, key, value) => {
        if (!key.startsWith("command-catalog:")) return;
        io.commandStamps = false;
        if (signal.aborted || projects.forPath(t.path)?.project.path !== project) return;
        catalogs.delete(project);
        if (value.length > 16 * 1024 * 1024) return;
        // Bind dependencies to the stamps taken before reading those exact bytes.
        const data = JSON.parse(value);
        if (!data.deps?.length) return;
        const files = data.deps.map(row => row[0]);
        const versions = files.map(file => observed.get(file));
        if (!versions.every(Boolean)) return;
        data.deps = files.map((file, i) => [file, versions[i]]);
        // ConfigDumpInfo takes precedence when it appears after a fallback to Configuration.
        if (files[0] === "/project/cf/Configuration.xml") {
          files.push("/project/cf/ConfigDumpInfo.xml");
          versions.push("missing");
        }
        if (files.length > 4096) return;
        retain(project, { root, key, value: JSON.stringify(data), files, stamps: versions });
      };
    }
    return { install, verified: !!current };
  }

  async function read(t, controller) {
    const { signal } = controller;
    const project = projects.forPath(t.path)?.project;
    const saved = recall(project?.path);
    const url = "document?path=" + encodeURIComponent(t.path);
    async function request(format) {
      const headers = { "X-Better-Tools-Form": format };
      if (format === "open-v1" && saved) headers["X-Better-Tools-Commands"] = "candidate";
      const response = await apiFetch(url, { headers, signal });
      const result = await response.json();
      if (!response.ok) throw Object.assign(Error(result.error), { status: response.status });
      signal.throwIfAborted();
      return result;
    }
    const firstView = request("open-v1");
    const frame = formCoreBridge.start(t);
    const view = await firstView;
    if (!view.firstView) return view;
    const index = bases(t, signal);
    if (view.commandCache && project?.kind === "configuration") {
      // Check the two indexes in parallel. A miss never waits for BasedOn to finish.
      if (view.basesReady && view.layout.pendingBases) index.prefetch();
      frame.commands = await commands(t, project.path, saved, signal);
      signal.throwIfAborted();
    }
    const prepared = Promise.withResolvers();
    controller.prioritize = prepared.resolve;
    const visible = formCoreBridge.first(frame, view, prepared.resolve, index);
    const aborted = () => prepared.reject(signal.reason);
    signal.addEventListener("abort", aborted, { once: true });
    try { await prepared.promise; }
    finally {
      signal.removeEventListener("abort", aborted);
      delete controller.prioritize;
    }
    signal.throwIfAborted();
    const [doc] = await Promise.all([request("properties-v1"), visible]);
    signal.throwIfAborted();
    await index.apply(doc);
    signal.throwIfAborted();
    return doc;
  }

  async function open(t) {
    const controller = new AbortController();
    t.opening = controller;
    const { signal } = controller;
    $("outline").textContent = $("formData").textContent = tr("Загрузка…");
    $("palette").replaceChildren();
    $("formData").refreshSource = null;
    $("outline").onclick = $("formData").onclick = null;
    $("formData").onkeydown = $("formData").onchange = null;
    $("filterOutline").disabled = $("dataFilter").disabled = true;
    paneTabs("elementTabs", t.leftPane || "elements");
    paneTabs("dataTabs", t.dataPane || "Реквизиты");
    $("extensionFormStatus").hidden = true;
    try {
      const doc = await read(t, controller);
      signal.throwIfAborted();
      const nodes = doc.propertyTemplates ? formCoreBridge.expandRows(doc) : doc.nodes;
      const props = new Map();
      let until = performance.now() + 8;
      for (const node of nodes) {
        for (const p of node.props) props.set(p.id, p);
        if (performance.now() >= until) {
          await yieldInput();
          signal.throwIfAborted();
          until = performance.now() + 8;
        }
      }
      window.prepareDocument(t, doc, false, props);
      formCoreBridge.attach(t);
    } catch (error) {
      if (!signal.aborted && active === t) {
        formCoreBridge.leave(t);
        $("preview").replaceChildren();
        $("outline").textContent = $("formData").textContent = error.message;
      }
      throw error;
    } finally {
      if (t.opening === controller) delete t.opening;
      if (!active?.opening) $("filterOutline").disabled = $("dataFilter").disabled = false;
    }
  }

  function whenReady(t, action) {
    const opening = t.opening;
    if (!opening) return;
    opening.prioritize?.();
    t.loading.then(() => {
      if (active === t && t.ready && !opening.signal.aborted) action();
    }, () => {});
  }

  // Ignore the previous tab's handlers. The chosen action resumes with the new data.
  document.addEventListener("click", event => {
    const t = active;
    if (!t?.opening || !event.target.closest("#structure, #formLook, #panelToggle")) return;
    event.stopImmediatePropagation();
    event.preventDefault();
    t.opening.prioritize?.();
    const button = event.target.closest("button");
    if (button?.dataset.pane) {
      const data = button.closest("#dataTabs");
      t.dataFirst = !!data;
      t[data ? "dataPane" : "leftPane"] = button.dataset.pane;
      paneTabs(data ? "dataTabs" : "elementTabs", button.dataset.pane);
      return;
    }
    if (button) whenReady(t, () => {
      if (button.isConnected && !button.hidden) button.click();
    });
  }, true);
  // The inspector is complete before this point. A selection or another tab
  // can supersede this initial paint without appending rows to a newer tree.
  async function panels(t, elements, data, finish) {
    const task = new AbortController();
    t.panelWork = task;
    async function fill(host, rows) {
      if (rows.length <= 64) {
        host.innerHTML = rows.join("");
        return true;
      }
      // Detached nodes defer all style and layout work to a single frame.
      // Lay out batches below the loading message, outside the scrollport.
      const loading = document.createElement("div");
      loading.style.height = "100%";
      loading.textContent = tr("Загрузка…");
      host.inert = true;
      host.setAttribute("aria-busy", "true");
      host.replaceChildren(loading);
      function unlock() {
        host.inert = false;
        host.removeAttribute("aria-busy");
        loading.remove();
      }
      task.signal.addEventListener("abort", unlock, { once: true });
      try {
        for (let i = 0; i < rows.length; i += 128) {
          host.insertAdjacentHTML("beforeend", rows.slice(i, i + 128).join(""));
          await yieldInput();
          if (task.signal.aborted) return false;
        }
        return true;
      } finally {
        task.signal.removeEventListener("abort", unlock);
        if (!task.signal.aborted) unlock();
      }
    }
    try {
      for (const panel of t.dataFirst ? [data, elements] : [elements, data]) {
        for (const { host, rows } of panel) {
          if (!await fill(host, rows) || task.signal.aborted) return;
        }
        if (task.signal.aborted) return;
      }
      finish();
    } finally {
      if (t.panelWork === task) delete t.panelWork;
    }
  }

  function remember(t, next) {
    if (t !== next) formCoreBridge.leave(t);
    if (t.ready) t.scrolls = ["outline", "formData", "preview"].map(id => [id, $(id).scrollLeft, $(id).scrollTop]);
  }

  function modes(t, parent) {
    const form = t.mode === "form", n = t.n;
    $("splitter").hidden = !form;
    $("layoutToggle").hidden = !form;
    $("work").classList.toggle("withForm", form);
    $("work").classList.toggle("onlyPreview", !!t.onlyPreview);
    $("formModes").hidden = parent.mode !== "form";
    const formCode = parent.n.children?.find(x => x.kind === "bsl");
    $("formDesign").setAttribute("aria-selected", String(form));
    $("formModule").setAttribute("aria-selected", String(!!t.formTab));
    $("formModule").disabled = !formCode;
    $("formModule").title = formCode ? tr("Открыть модуль формы") : tr("В выгрузке отсутствует модуль формы");
    $("formDesign").onclick = () => { if (!form) activate(parent).catch(e => notice(e.message)); };
    $("formPurpose").hidden = $("formEvents").hidden = $("bindCommand").hidden = $("placeFormFields").hidden = true;
    $("formDescriptor").hidden = !form;
    $("formDescriptor").title = tr("Свойства описания формы в отдельном файле");
    $("formDescriptor").onclick = () => show(n, "object");
    $("formModule").onclick = () => { if (form && formCode) show(formCode).catch(e => notice(e.message)); };
  }

  async function restart(t) {
    await t.loading.catch(() => {});
    return active === t;
  }
  async function restorePanels(t) {
    const painting = t.panelsReady;
    if (painting) {
      await painting;
      if (t.panelsReady === painting) delete t.panelsReady;
      if (active !== t) return false;
    }
    for (const [id, x, y] of t.scrolls || []) $(id).scrollTo(x, y);
    return true;
  }
  return { open, panels, nextFrame, remember, modes, restart, restorePanels, whenReady };
})();
