// A first view has no editing rights. Only publish the maps after all properties arrive.
window.formOpening = (() => {
  const yieldInput = () => window.scheduler?.yield?.() || new Promise(done => setTimeout(done));

  async function read(t, controller) {
    const { signal } = controller;
    const url = "document?path=" + encodeURIComponent(t.path);
    async function request(format) {
      const response = await apiFetch(url, { headers: { "X-Better-Tools-Form": format }, signal });
      const result = await response.json();
      if (!response.ok) throw Object.assign(Error(result.error), { status: response.status });
      signal.throwIfAborted();
      return result;
    }
    const view = await request("open-v1");
    if (!view.firstView) return view;
    const prepared = Promise.withResolvers();
    const visible = formCoreBridge.first(t, view, prepared.resolve);
    await prepared.promise;
    signal.throwIfAborted();
    const [doc] = await Promise.all([request("compact-v1"), visible]);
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
    $("filterOutline").disabled = $("dataFilter").disabled = true;
    paneTabs("elementTabs", t.leftPane || "elements");
    paneTabs("dataTabs", t.dataPane || "Реквизиты");
    $("extensionFormStatus").hidden = true;
    try {
      const doc = await read(t, controller);
      signal.throwIfAborted();
      if (doc.propertyTemplates) formCoreBridge.expand(doc);
      const props = new Map();
      let until = performance.now() + 8;
      for (const node of doc.nodes) {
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

  // Ignore the previous tab's handlers. The chosen action resumes with the new data.
  document.addEventListener("click", event => {
    const t = active;
    if (!t?.opening || !event.target.closest("#structure, #formLook, #panelToggle")) return;
    event.stopImmediatePropagation();
    event.preventDefault();
    const button = event.target.closest("button");
    if (button?.dataset.pane) {
      const data = button.closest("#dataTabs");
      t.dataFirst = !!data;
      t[data ? "dataPane" : "leftPane"] = button.dataset.pane;
      paneTabs(data ? "dataTabs" : "elementTabs", button.dataset.pane);
      return;
    }
    if (button) t.loading.then(() => {
      if (active === t && t.ready && button.isConnected && !button.hidden) button.click();
    }, () => {});
  }, true);
  // The inspector is complete before this point. A selection or another tab
  // can supersede this initial paint without appending rows to a newer tree.
  async function panels(t, elements, data, finish) {
    const task = new AbortController();
    t.panelWork = task;
    async function fill(host, rows) {
      const staging = document.createElement("div");
      for (let i = 0; i < rows.length; i += 64) {
        staging.insertAdjacentHTML("beforeend", rows.slice(i, i + 64).join(""));
        await yieldInput();
        if (task.signal.aborted) return false;
      }
      host.replaceChildren(...staging.childNodes);
      return true;
    }
    try {
      for (const draw of t.dataFirst ? [data, elements] : [elements, data]) {
        await draw(fill);
        if (task.signal.aborted) return;
      }
      finish();
    } finally {
      if (t.panelWork === task) delete t.panelWork;
    }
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
  return { open, panels, restart, restorePanels };
})();
