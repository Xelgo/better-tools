window.templateModes = ["plaintext", "html", "templateFile"];

window.openTemplateFile = async function openTemplateFile(node, request) {
  const path = node.path;
  const { revision, support, size } = await api("document", path);
  if (request !== treeRequest) return;
  const dialog = $("templateDialog"), input = $("templateFile"), error = $("templateError");
  const load = $("templateLoad"), download = $("templateExport"), ok = $("templateOK");
  const title = node.parent.label, xml = path.endsWith(".xml");
  $("templateTitle").textContent = node.label;
  $("templateName").textContent = title;
  $("templateIcon").innerHTML = nodeIcon(node);
  input.accept = xml ? ".xml" : "";
  input.value = "";
  error.textContent = "";
  let busy = false;

  function update() {
    const file = input.files[0];
    const length = file?.size ?? size;
    const label = file ? file.name : size == null ? tr("Файл не загружен") : tr("В макете");
    $("templateInfo").textContent = [
      label, length == null ? "" : length.toLocaleString(document.documentElement.lang || "ru") + " " + tr.n(length, "байт|байт|байт"),
      support === 0 ? tr("Только чтение") : "",
    ].filter(Boolean).join(" · ");
    load.disabled = busy || support === 0;
    download.disabled = busy || length == null;
    ok.disabled = $("templateCancel").disabled = $("templateClose").disabled = busy;
  }
  async function run(action) {
    if (busy) return;
    busy = true;
    error.textContent = "";
    update();
    try {
      await action(input.files[0]);
    } catch (e) {
      error.textContent = e.message;
    } finally {
      busy = false;
      update();
    }
  }
  load.onclick = () => input.click();
  input.onchange = () => {
    error.textContent = "";
    update();
  };
  download.onclick = () => run(async file => {
    let blob = file;
    if (!blob) {
      const response = await fetch("/api/template-file?" + new URLSearchParams({ path, revision }));
      if (!response.ok) throw Error((await response.json()).error);
      blob = await response.blob();
    }
    const link = document.createElement("a");
    link.href = URL.createObjectURL(blob);
    link.download = file?.name || title + (xml ? ".xml" : ".bin");
    link.click();
    URL.revokeObjectURL(link.href);
  });
  ok.onclick = () => run(async file => {
    if (file) {
      const result = await metadataTools.post("save", { path, revision }, file);
      node.exists = true;
      paint();
      if (result.build) projects.progress(result.build);
      else status(tr("Сохранено · {title}", { title: (title) + "" }));
      if (xml) await refreshSourceTabs(path);
    }
    dialog.close();
  });
  $("templateCancel").onclick = $("templateClose").onclick = () => dialog.close();
  dialog.oncancel = e => { if (busy) e.preventDefault(); };
  dialog.onclose = () => { input.value = ""; };
  update();
  dialog.showModal();
};
