// Calls that leave the client for the server have a color of their own in the main editor.
window.serverCalls = (() => {
  // Neither is used by the other groups of the palette, and both are readable on the default backgrounds.
  const colors = { light: "#d1009f", dark: "#b5f03c" };
  const client = new Set(["наклиенте", "atclient"]);
  // Without a directive the method belongs to the server.
  const server = new Set(["", "насервере", "atserver", "насерверебезконтекста", "atservernocontext"]);
  const self = new Set(["этотобъект", "thisobject", "этаформа", "thisform"]);
  const call = /(?<![\p{L}\d_])(?:([\p{L}_][\p{L}\d_]*)\s*\.\s*)?([\p{L}_][\p{L}\d_]*)\s*\(/gu;
  // A property of another value, a type or a declaration.
  const otherName = /(?:\.|(?<![\p{L}\d_])(?:Новый|New|Процедура|Procedure|Функция|Function))$/iu;
  // One bit for each kind of a client. The other names of the preprocessor mean the server.
  const everyClient = 31;
  const clients = new Map(Object.entries({
    клиент: 31, client: 31, наклиенте: 31, atclient: 31, тонкийклиент: 1, thinclient: 1, вебклиент: 2, webclient: 2,
    толстыйклиентуправляемоеприложение: 4, thickclientmanagedapplication: 4,
    мобильноеприложениеклиент: 8, mobileappclient: 8, мобильныйклиент: 16, mobileclient: 16,
  }));
  // The mark does not grow with the text typed next to it: 1 is NeverGrowsWhenTypingAtEdges.
  const options = { inlineClassName: "serverCall", description: "server-call", stickiness: 1 };
  const marks = new WeakMap();
  // The answers of the reader by the path of the description. An empty one is still being read or could not be read.
  const modules = new Map();
  let used = new Set();
  let settings = JSON.parse(document.documentElement.dataset.serverCalls || "{}");

  /** The clients that keep the code after "#Если". */
  function clientsFor(condition) {
    const flat = condition.replace(/\(([^()]*)\)/g, (_, part) => " " + clientsFor(part) + " ");
    if (flat !== condition) return clientsFor(flat);
    let any = 0, every = everyClient, not = false;
    for (const word of condition.toLowerCase().match(/[\p{L}\d]+/gu) || []) {
      if (word === "тогда" || word === "then") break;
      if (word === "или" || word === "or") {
        any |= every;
        every = everyClient;
      } else if (word === "не" || word === "not") not = !not;
      else if (word !== "и" && word !== "and") {
        const value = /^\d/.test(word) ? Number(word) : clients.get(word) || 0;
        every &= not ? everyClient & ~value : value;
        not = false;
      }
    }
    return any | every;
  }

  function properties(path) {
    used.add(path);
    return modules.get(path);
  }

  function find({ path, model, n }) {
    const common = /^((?:@\w+\/)?CommonModules\/[^/]+)\/Ext\/Module\.bsl$/.exec(path);
    // The module of the application runs only on the client and has no directives either.
    const whole = common || /^(?:@\w+\/)?Ext\/ManagedApplicationModule\.bsl$/.test(path);
    if (common ? !properties(common[1] + ".xml")?.client :
      !whole && !/\/Ext\/(?:Form\/Module|CommandModule)\.bsl$/.test(path)) return [];
    const { routines, moduleScope } = bslOutline(model);
    const own = new Set(whole ? [] : routines.filter(r => server.has(r.directive)).map(r => r.name.toLowerCase()));
    const others = new Map(bslContext.group("CommonModule", n).map(item => [item.label.toLowerCase(), item.path]));
    const found = [], blocks = [];
    let here = everyClient, index = -1;
    model.getLinesContent().forEach((text, i) => {
      const line = i + 1;
      const [, word, condition] = text.includes("#") && /^\s*#\s*(\p{L}+)(.*)/u.exec(text) || [];
      if (word) {
        const name = word.toLowerCase();
        if (name === "если" || name === "if") blocks.push({ outer: here, rest: here });
        const block = blocks.at(-1);
        if (!block) return;
        if (["если", "if", "иначеесли", "elsif", "иначе", "else"].includes(name)) {
          here = block.rest & (name === "иначе" || name === "else" ? everyClient : clientsFor(condition));
          block.rest &= ~here;
        } else if (name === "конецесли" || name === "endif") here = blocks.pop().outer;
        return;
      }
      while (routines[index + 1]?.line <= line) index++;
      const routine = routines[index];
      if (!here || !routine || line > routine.end || !text.includes("(")) return;
      const onClient = client.has(routine.directive);
      if (!whole && !onClient && server.has(routine.directive)) return;
      const code = bslCodeLine(text);
      for (const hit of code.matchAll(call)) {
        const owner = hit[1]?.toLowerCase(), name = hit[2];
        if (!owner || self.has(owner)) {
          // A method for both sides cannot call the server methods of its module, only the common modules.
          if (!onClient || !own.has(name.toLowerCase())) continue;
        } else {
          if (!others.has(owner) || routine.variables.has(owner) ||
            moduleScope.variables.get(owner)?.kind === "Переменная") continue;
          const target = properties(others.get(owner));
          // A module that also works on the client is called there.
          if (!target?.serverCall || target.client) continue;
        }
        if (otherName.test(code.slice(0, hit.index).trimEnd())) continue;
        const end = hit.index + hit[0].slice(0, -1).trimEnd().length + 1;
        found.push(new monaco.Range(line, end - name.length, line, end));
      }
    });
    return found;
  }

  function paint(t = active) {
    if (t?.mode !== "bsl" || !t.model || t.model.isDisposed()) return;
    used = new Set();
    const found = settings.off ? [] : find(t);
    marks.set(t.model, t.model.deltaDecorations(marks.get(t.model) || [], found.map(range => ({ range, options }))));
    void read([...used].filter(path => !modules.has(path)));
  }

  async function post(route, body) {
    const response = await fetch("/api/" + route, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-1C-Editor": "1" },
      body: JSON.stringify(body),
    });
    if (!response.ok) throw Error((await response.json()).error);
    return response.json();
  }

  /** One request for all the common modules that the code calls. Each is read once until its description changes. */
  async function read(paths) {
    const waiting = {};
    for (const path of paths) modules.set(path, waiting);
    try {
      for (let i = 0; i < paths.length; i += 128) {
        const answer = await post("common-modules", { paths: paths.slice(i, i + 128) });
        for (const [path, value] of Object.entries(answer))
          // The description could have changed again meanwhile.
          if (modules.get(path) === waiting) modules.set(path, value);
      }
      if (paths.length) paint();
    } catch {
      // Without the properties the calls keep their usual color.
    }
  }

  /** Follows the changes on the disk. Without a native watcher the stamps of the called modules are compared. */
  async function refresh(changes, changed, manual) {
    const all = manual || changes.reset || changes.roots.length;
    let stale = all || [...changed].some(path => /^(?:@\w+\/)?(?:CommonModules\/[^/]+|Configuration)\.xml$/.test(path));
    if (all) modules.clear();
    for (const path of changed) modules.delete(path);
    const known = [...used].filter(path => modules.get(path)?.stamp).slice(0, 128);
    if (changes.polling && known.length) {
      const stamps = await post("metadata-stamps", { paths: known }).catch(() => ({}));
      for (const path of known) {
        if (!(path in stamps) || stamps[path] === modules.get(path)?.stamp) continue;
        modules.delete(path);
        stale = true;
      }
    }
    if (stale) paint();
  }

  function show() {
    for (const theme of ["light", "dark"])
      document.body.style.setProperty("--server-call-" + theme, settings[theme] || colors[theme]);
  }

  function valid(value) {
    return !!value && typeof value === "object" && !Array.isArray(value) && Object.entries(value).every(([key, item]) =>
      key === "off" ? item === true : Object.hasOwn(colors, key) && typeof item === "string" && /^#[0-9a-f]{6}$/i.test(item));
  }

  show();
  return {
    colors, paint, refresh, valid,
    settings: () => ({ ...settings }),
    async save(next) {
      if (JSON.stringify(next) === JSON.stringify(settings)) return;
      settings = (await post("server-calls", { serverCalls: next })).serverCalls;
      show();
      paint();
    },
  };
})();
