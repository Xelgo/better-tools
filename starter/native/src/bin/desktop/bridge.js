// This runs before the web application. Never expose native actions to an embedded form.
function installBridge(origin, key, smoke, form, dev, version, createMenu) {
  if (window !== window.top || location.href !== origin) return;
  const send = window.ipc.postMessage.bind(window.ipc);
  const notify = (action, data, id) => send(JSON.stringify({ key, action, data, id }));
  const pending = new Map();
  let sequence = 0;
  function call(action, data) {
    if (location.href !== origin) return Promise.reject(Error("Invalid IDE document"));
    if (pending.size && action !== "reveal") {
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
  const dispatch = {
    debug() {
      debugPending?.();
    },
    reply(id, value, message) {
      const entry = pending.get(id);
      pending.delete(id);
      if (message) entry?.reject(Error(message));
      else entry?.resolve(value);
    },
    async checkChanges(id) {
      // Ask the IDE's own beforeunload handlers, including pending writes and unsaved tabs.
      try {
        await Promise.race([Promise.resolve(window.flushTabs?.()), new Promise(r => setTimeout(r, 2000))]);
      } finally {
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
  const mac = /Mac/.test(navigator.platform);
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
