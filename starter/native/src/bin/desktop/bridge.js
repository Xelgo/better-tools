// This runs before the web application. Never expose native actions to an embedded form.
function installBridge(origin, key, smoke, form, dev, version, nativePanels, linux, macos, createMenu) {
  if (window !== window.top || location.href !== origin) return;
  const send = window.ipc.postMessage.bind(window.ipc);
  const notify = (action, data, id) => send(JSON.stringify({ key, action, data, id }));
  const pending = new Map();
  let sequence = 0;
  // A clipboard read or write opens no dialog of its own: it waits for its own answer, because an
  // empty one would look like an empty clipboard.
  const quiet = ["reveal", "clipboard", "clipboardWrite"];
  function call(action, data) {
    if (location.href !== origin) return Promise.reject(Error("Invalid IDE document"));
    if (pending.size && !quiet.includes(action)) {
      return Promise.resolve(action === "settings" ? { canceled: true } : "");
    }
    return new Promise((resolve, reject) => {
      const id = ++sequence;
      pending.set(id, { resolve, reject });
      notify(action, data, id);
    });
  }
  let open;
  let debugPending;
  const mac = /Mac/.test(navigator.platform);
  const dispatch = {
    debug() {
      debugPending?.();
    },
    // The shell owns the window of a detached panel only where it creates it itself.
    panelWindows: nativePanels,
    panelClosed(id) {
      notify("panelClosed", id);
    },
    panelTitle(id, title) {
      notify("panelTitle", { id, title });
    },
    // The close button of a panel window: the page returns the panel, then reports it closed.
    panelWindowClose(id) {
      window.oneCPanelClose?.(id);
    },
    // WebKit does not pass a key that the page of a panel left to the menu of the application:
    // the page hands the keys of the menu to the shell.
    menuKey(id, letter) {
      if (nativePanels && mac) notify("menuKey", { id, letter });
    },
    linuxEditorClipboard(letter) {
      if (linux) notify("linuxEditorClipboard", letter);
    },
    reply(id, value, message) {
      const entry = pending.get(id);
      pending.delete(id);
      if (message) entry?.reject(Error(message));
      else entry?.resolve(value);
    },
    async checkChanges(id, reload) {
      // Ask the IDE's own beforeunload handlers, including pending writes and unsaved tabs.
      try {
        await Promise.race([Promise.resolve(window.flushTabs?.()), new Promise(r => setTimeout(r, 2000))]);
      } finally {
        // Drafts kept for a reload survive only that reload, not the end of the program.
        if (!reload) window.ideLanguage?.cancelReload();
        const allowed = window.dispatchEvent(new Event("beforeunload", { cancelable: true }));
        notify("checked", { id, allowed });
      }
    },
    document(target) {
      if (target.path) open(target.project, target.path);
      if (!smoke) return;
      notify("probe", target.path ? "open file" : "open workspace");
      const check = async () => {
        const tree = document.querySelectorAll("#tree *").length;
        const path = active?.ready && active.path || "";
        if (target.path && !path.endsWith(target.path)) return setTimeout(check, 100);
        const result = { ready: true, tree, title: document.title, url: location.href, document: path };
        try {
          const model = monaco.editor.createModel("Процедура Тест()\nКонецПроцедуры", "bsl");
          const before = model.getValue();
          model.pushEditOperations([], [{ range: new monaco.Range(1, 11, 1, 15), text: "Проба" }], () => null);
          model.pushStackElement();
          const changed = model.getValue().includes("Проба");
          await model.undo();
          result.bsl = changed && model.getValue() === before && model.getLanguageId() === "bsl";
          model.dispose();
          notify("probe", "Monaco undo finished");
          if (form) {
            await show(await resolveFileNode(form), "form", false);
            notify("probe", "form opened");
            for (let i = 0; i < 100; i++) {
              const frame = document.querySelector("#preview iframe")?.contentDocument;
              result.preview = frame?.body?.querySelectorAll("*").length || 0;
              if (result.preview) break;
              await new Promise(r => setTimeout(r, 100));
            }
          }
        } catch (error) {
          result.ready = false;
          result.error = String(error);
        }
        // A detached panel must come back into the IDE without a window of its own left behind.
        // The shell reports the native windows that are really on screen after every step.
        try {
          const sleep = ms => new Promise(r => setTimeout(r, ms));
          const detached = id => !!panelDock.findDetached(id);
          const waitFor = async done => {
            for (let i = 0; i < 100 && !done(); i++) await sleep(50);
            return done();
          };
          const detach = id => document.querySelector("#" + id + " .panelDetach")?.click();
          const probe = async step => { notify("panelProbe", step); await sleep(50); };
          let child;
          for (let cycle = 1; cycle <= 3; cycle++) {
            detach("navigator");
            if (!await waitFor(() => detached("navigator"))) throw Error("панель не открепилась: " + cycle);
            const panel = panelDock.findDetached("navigator");
            if (!child) {
              child = panel.ownerDocument.defaultView;
              result.panelDetached = !!child;
              result.panelTitle = child?.document.title || "";
              result.panelSize = [child?.outerWidth || 0, child?.outerHeight || 0];
            }
            await probe("detach " + cycle);
            panel.querySelector(".panelDetach").click();
            if (!await waitFor(() => !detached("navigator"))) throw Error("панель не вернулась: " + cycle);
            await probe("return " + cycle);
          }
          // Two panels at once: the navigator and the properties of the open form. The properties
          // are hidden until they are asked for, as a user does with F4.
          if (document.getElementById("inspector").hidden)
            document.getElementById("panelToggle")?.click();
          // One after another, as a user does: the second window must not take the first one away.
          detach("navigator");
          if (!await waitFor(() => detached("navigator"))) throw Error("первая из двух панелей не открепилась");
          await probe("detach first");
          detach("inspector");
          if (!await waitFor(() => detached("inspector"))) throw Error("вторая панель не открепилась");
          await sleep(300);
          if (!detached("navigator") || !detached("inspector"))
            throw Error("две панели не открепились");
          await probe("detach two");
          panelDock.findDetached("navigator").querySelector(".panelDetach").click();
          panelDock.findDetached("inspector").querySelector(".panelDetach").click();
          if (!await waitFor(() => !detached("navigator") && !detached("inspector")))
            throw Error("две панели не вернулись");
          await probe("return two");
          result.panelReturned = !detached("navigator") && !detached("inspector");
          result.panelClosed = await waitFor(() => child?.closed === true);
          notify("probe", "detached panels returned");
        } catch (error) {
          result.panelError = String(error);
        }
        // The shell has no page of its own: the reason of a refusal is only in the page's status.
        result.panelStatus = document.getElementById("status")?.textContent || "";
        notify("smoke", result);
      };
      setTimeout(check, 100);
    },
  };
  Object.defineProperty(window, "btDesktop", { value: Object.freeze(dispatch) });
  window.oneCChooseFolder = (name = "") => call("folder", { name });
  window.oneCChooseFile = (mode, name = "") => call("file", { mode, name });
  window.oneCSaveSettings = (name, text) => call("settings", { name, text });
  window.oneCRevealBuild = id => call("reveal", { id });
  // WebKit shows the page only text/plain and forgets the gesture of the user after the answer of
  // the server: the shell reads and writes the targets that the page copies. WebKitGTK writes
  // them itself, so it only reads.
  if (linux) window.oneCReadClipboard = mime => call("clipboard", { mime });
  if (macos) {
    window.oneCReadClipboard = mime => call("clipboard", { mime });
    window.oneCWriteClipboard = (mime, text, data) => {
      // The shell drops a request over 80 MB without an answer, and the page would wait for ever.
      const copy = { mime, text, data };
      if (new Blob([JSON.stringify(copy)]).size > 79 * 1024 * 1024) return Promise.reject(Error("too-large"));
      return call("clipboardWrite", copy);
    };
  }
  window.oneCToolbar = { onOpen(handler) { this.open = handler; } };
  window.oneCOpenDocument = handler => {
    if (!document.getElementById("btMenuBar")) createMenu(notify, version);
    open = handler;
    notify("ready", document.documentElement.lang);
  };
  // The native menu of macOS follows the language of the page.
  window.oneCLanguage = lang => notify("language", lang);
  window.oneCTheme = theme => notify("theme", theme);
  window.oneCReload = () => notify("requestReload");
  // A WebKit reload from the built-in page menu can skip beforeunload.
  // Keep the editor and input context menus, but suppress the page menu.
  window.addEventListener("contextmenu", event => {
    if (!event.target.closest("input,textarea,[contenteditable=true]")) event.preventDefault();
  });
  window.oneCErrorArrival = {
    onPending(handler) { debugPending = handler; },
    raise: () => notify("focus"),
  };
  // Let the IDE use the browser versions of its debug and panel menus.
  addEventListener("keydown", event => {
    // Cmd zooms on macOS as Ctrl does elsewhere. ideSettings never binds Meta with the sign keys.
    if ((event.ctrlKey || mac && event.metaKey) && !event.altKey && ["Equal", "Minus", "Digit0"].includes(event.code) && !event.defaultPrevented) {
      event.preventDefault();
      notify("zoom", { Equal: 1, Minus: -1, Digit0: 0 }[event.code]);
    } else if (dev && (event.ctrlKey || event.metaKey) && event.code === "KeyR") {
      event.preventDefault();
      window.oneCReload();
    } else if (event.key === "F11" && !event.defaultPrevented && !event.shiftKey) {
      event.preventDefault();
      notify("fullscreen");
    }
  });
}
