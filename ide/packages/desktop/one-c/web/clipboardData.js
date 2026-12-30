window.ideClipboard = (() => {
  const limit = 32 * 1024 * 1024;
  let writing;

  async function write(mime, snapshot) {
    const {text, data, count} = await snapshot;
    const blob = new Blob([JSON.stringify(data)], {type:mime.slice(4)});
    if (blob.size > limit) throw Error(tr("Выделенные элементы занимают больше 32 МБ."));
    await navigator.clipboard.write([new ClipboardItem({
      "text/plain": new Blob([text], {type:"text/plain"}), [mime]:blob,
    })]);
    status(tr("Скопировано элементов — {count}", { count: (count) + "" }));
  }

  async function copy(mime, snapshot) {
    const work = writing = write(mime, snapshot);
    try { await work; }
    finally { if (writing === work) writing = null; }
  }

  async function pageText(mime) {
    const data = (await navigator.clipboard.read()).find(item => item.types.includes(mime));
    return data ? data.getType(mime).then(blob => blob.text()) : null;
  }

  async function read(mime, message) {
    if (writing) await writing;
    // WebKitGTK shows the page only text/plain: there the shell reads the target of the copy.
    const text = window.oneCReadClipboard ? await window.oneCReadClipboard(mime) : await pageText(mime);
    if (text === null && message === null) return;
    if (text === null) throw Error(message);
    if (new Blob([text]).size > limit) throw Error(tr("В буфере больше 32 МБ."));
    return JSON.parse(text);
  }

  function clipboardError(error) {
    if (error.name === "NotAllowedError")
      throw Error(tr("В настройках браузера разрешите сайту доступ к буферу обмена."));
    throw error;
  }

  return {
    copy: (mime, snapshot) => copy(mime, snapshot).catch(clipboardError),
    read: (mime, message) => read(mime, message).catch(clipboardError),
  };
})();
