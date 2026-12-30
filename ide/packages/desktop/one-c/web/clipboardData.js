window.ideClipboard = (() => {
  const limit = 32 * 1024 * 1024;
  let writing, copies = 0;
  // The shell of the Rust window owns the clipboard where the web view cannot: WebKit shows the
  // page only text/plain and forgets the gesture of the user after the answer of the server.
  // A missing name keeps navigator.clipboard of Electron and the browser.
  const shell = {
    read: () => typeof window.oneCReadClipboard === "function",
    write: () => typeof window.oneCWriteClipboard === "function",
  };

  async function write(mime, snapshot) {
    const serial = ++copies;
    const {text, data, count} = await snapshot;
    // A slow answer to an earlier copy must not replace a later one.
    if (serial !== copies) return;
    const json = JSON.stringify(data);
    const blob = new Blob([json], {type:mime.slice(4)});
    if (blob.size > limit) throw Error(tr("Выделенные элементы занимают больше 32 МБ."));
    if (shell.write()) await shellWrite(mime, text, json);
    else await navigator.clipboard.write([new ClipboardItem({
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
    if (!data) return null;
    const blob = await data.getType(mime);
    // A huge blob is not decoded at all.
    if (blob.size > limit) throw Error(tr("В буфере больше 32 МБ."));
    return blob.text();
  }

  // The shell refuses a read with a short reason of its own: the page says it in the user's language.
  async function shellText(mime) {
    try {
      return await window.oneCReadClipboard(mime);
    } catch (error) {
      if (error.message === "too-large") throw Error(tr("В буфере больше 32 МБ."));
      throw Error(tr("Не удалось прочитать буфер обмена."));
    }
  }

  // The shell writes both texts of the copy itself and answers only after the write.
  async function shellWrite(mime, text, data) {
    try {
      await window.oneCWriteClipboard(mime, text, data);
    } catch (error) {
      if (error.message === "too-large") throw Error(tr("Выделенные элементы занимают больше 32 МБ."));
      throw Error(tr("Не удалось записать буфер обмена."));
    }
  }

  async function read(mime, message) {
    // A paste that comes while a copy is in progress waits for it: the shell writes the copy only
    // after the answer of the server, and the previous clipboard must not be pasted instead.
    if (writing) await writing;
    // WebKit shows the page only text/plain: there the shell reads the target of the copy.
    const text = shell.read() ? await shellText(mime) : await pageText(mime);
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
