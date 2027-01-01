const $ = (id) => document.getElementById(id) ?? window.panelDock?.findDetached?.(id) ?? null;
let editor;
const monacoReady = new Promise((ok, fail) => {
  require.config({
    // HTML Worker 无法从相对地址加载语言模块，主线程和 Worker 必须使用同一个绝对地址。
    paths: { vs: new URL("vendor/monaco-editor/min/vs", document.baseURI).href },
    "vs/nls": document.documentElement.lang === "en" ? {} : { availableLanguages: { "*": "ru" } },
  });
  require(["vs/editor/editor.main"], ok, fail);
});

// One outline per model revision, shared by the selector, completion and F12.
const bslOutlines = new WeakMap();
const bslDeclaration =
  /^(\s*(?:(?:Асинх|Async)\s+)?(Процедура|Procedure|Функция|Function|#\s*(?:Область|Region))\s+)([\p{L}_][\p{L}\d_]*)/iu;
// The annotations of the extensions, such as &После, do not say where the method runs.
const bslDirective = /^\s*&\s*((?:НаКлиенте|НаСервере|AtClient|AtServer)\p{L}*)\s*(?:\/\/.*)?$/iu;
const bslVarStart = /^\s*(?:Перем|Var)(?=\s|$)/i;
const bslVariable = /(\s*)([\p{L}_][\p{L}\d_]*)(?:\s+(?:Экспорт|Export))?\s*([,;]|$)/iuy;
const bslAssignment = /(?:^|;)\s*([\p{L}_][\p{L}\d_]*)\s*=\s*/gu;
const bslLoop = /(?:^|;)\s*(?:Для\s+(?:Каждого\s+)?|For\s+(?:Each\s+)?)([\p{L}_][\p{L}\d_]*)\s*(?==|\s+(?:Из|In)\s)/giu;
function bslCodeLine(text) {
  return text.replace(/(?:^\s*\|[^"]*(?:""[^"]*)*"?)|"(?:[^"]|"")*"?|(?:\/\/.*$)/g, value => " ".repeat(value.length));
}

// Only a literal path can be inspected while typing, e.g. Items[0].Price.
const bslInspectable = /(?:^|[,(=+*/%<>-])\s*([\p{L}_][\p{L}\d_]*(?:\s*(?:\.\s*[\p{L}_][\p{L}\d_]*|\[\s*\d+\s*\]))*)\s*$/u;
function bslInspectionPath(before) {
  const match = bslInspectable.exec(before);
  if (!match) return;
  const chain = match[1].match(/[\p{L}_][\p{L}\d_]*|\d+/gu).map(s => /^\d/.test(s) ? Number(s) : s);
  if (chain.some(part => typeof part === "number" && !Number.isSafeInteger(part))) return;
  return chain;
}

window.bslHoverTarget = (model, pos) => {
  const word = model.getWordAtPosition(pos);
  if (!word || !/^[\p{L}_]/u.test(word.word)) return;
  const line = bslCodeLine(model.getLineContent(pos.lineNumber));
  const end = word.endColumn - 1;
  if (line.slice(word.startColumn - 1, end) !== word.word || /^\s*\(/.test(line.slice(end))) return;
  const member = /\.\s*$/.test(line.slice(0, word.startColumn - 1));
  const path = member ? bslInspectionPath(line.slice(0, end)) : [word.word];
  return path && { word, path };
};

function rememberVariable(scope, name, line, column, kind) {
  const key = name.toLowerCase();
  if (!scope.variables.has(key)) scope.variables.set(key, { name, line, column, kind });
}

function readBslParameters(text, line, scope, offset = 0) {
  const code = bslCodeLine(text);
  const end = code.indexOf(")");
  const params = end < 0 ? code : code.slice(0, end);
  for (const match of params.matchAll(/(?:^|[(,])\s*(?:(?:Знач|Val)\s+)?([\p{L}_][\p{L}\d_]*)/giu)) {
    rememberVariable(scope, match[1], line, offset + match.index + match[0].length - match[1].length + 1, "Параметр");
  }
  return end < 0;
}

// A comma can continue a declaration after a comment or on the next line.
function readBslVariables(text, line, children, continuing, scope) {
  const code = text.split("//", 1)[0].trimEnd();
  let offset = 0;
  while (offset < code.length) {
    const start = bslVarStart.exec(code.slice(offset));
    if (start) offset += start[0].length;
    else if (!continuing) return false;
    if (offset === code.length) return true;
    bslVariable.lastIndex = offset;
    const variable = bslVariable.exec(code);
    if (!variable) return false;
    const [, spaces, name, delimiter] = variable;
    const column = offset + spaces.length + 1;
    children.push({ kind: "Переменная", name, line, column });
    rememberVariable(scope, name, line, column, "Переменная");
    offset = bslVariable.lastIndex;
    continuing = delimiter === ",";
  }
  return continuing;
}

window.openHandler = async function openHandler(t, name, command = false, form = t.n) {
  const m = form.children?.find((n) => n.kind === "bsl");
  if (command) {
    // 先在当前模型中查找过程，避免在绑定失效时切换到空编辑器。
    const tab = m && getDraft(m, "bsl");
    try {
      if (tab) await ensureLoaded(tab);
    } catch (error) {
      if (active === t) status(error.message, true);
      return;
    }
    if (active !== t || (tab && !tabs.includes(tab))) return;
    const method = tab && bslOutline(tab.model).methods.find(item =>
      item.kind === "Процедура" && item.name.toLowerCase() === name.toLowerCase());
    if (!method) {
      const message = tr("Процедура «{name}» не обнаружена в модуле формы.", { name });
      status(message, true);
      return ask(message, { title: tr("Действие"), yes: tr("ОК"), no: "" });
    }
    tab.view = undefined;
    await activate(tab);
    if (active === tab) window.jumpLine(method.line, method.column);
    return;
  }
  if (!m) {
    status(tr("Для этого объекта модуль отсутствует"), true);
    return;
  }
  // An explicit jump supersedes the form module's saved cursor and pending highlights.
  if (t.moduleTab) t.moduleTab.view = undefined;
  const tab = await show(m);
  if (active !== tab || !tab?.ready) return;
  const fn = tab.methods.find((x) => normalized(x.name) === normalized(name.split(".").pop()));
  if (fn) window.jumpLine(fn.line, fn.column);
  else status(tr("Обработчик не найден в этом модуле · {name}", { name: (name) + "" }), true);
};

function bslOutline(model) {
  const version = model.getVersionId();
  const cached = bslOutlines.get(model);
  if (cached?.version === version) return cached;
  const root = { key: "", children: [] };
  const stack = [root];
  const methods = [];
  const moduleScope = { variables: new Map() };
  const routines = [];
  let scope = moduleScope, parameters = false;
  const occurrences = new Map();
  function closeMethod(line) {
    if (scope !== moduleScope) scope.end = line;
    scope = moduleScope;
    parameters = false;
    const index = stack.findIndex((item) => item.kind === "Процедура" || item.kind === "Функция");
    if (index > 0) stack.length = index;
  }
  let continuingVars = false, directive = "";
  for (let line = 1, count = model.getLineCount(); line <= count; line++) {
    const text = model.getLineContent(line);
    const startsVars = bslVarStart.test(text);
    if (continuingVars || startsVars) {
      directive = "";
      continuingVars = readBslVariables(text, line, stack.at(-1).children, continuingVars, scope);
      if (continuingVars || startsVars) continue;
    }
    if (/^\s*#\s*(?:КонецОбласти|EndRegion)(?=\s|\/|$)/i.test(text)) {
      if (stack.at(-1).kind !== "Область") closeMethod(line);
      if (stack.at(-1).kind === "Область") stack.pop();
      continue;
    }
    if (/^\s*(?:КонецПроцедуры|EndProcedure|КонецФункции|EndFunction)(?=[\s;/]|$)/i.test(text)) {
      closeMethod(line);
      continue;
    }
    const match = bslDeclaration.exec(text);
    if (!match) {
      const context = bslDirective.exec(text);
      if (context) directive = context[1].toLowerCase();
      else if (parameters) {
        parameters = readBslParameters(text, line, scope);
      } else if (text.includes("=") || /(?:Для|For)\s/iu.test(text)) {
        const code = bslCodeLine(text);
        for (const pattern of [bslAssignment, bslLoop]) {
          for (const hit of code.matchAll(pattern)) {
            const column = hit.index + hit[0].lastIndexOf(hit[1]) + 1;
            rememberVariable(scope, hit[1], line, column, "Присваивание");
          }
        }
      }
      continue;
    }
    const [, prefix, keyword, name] = match;
    const kind = keyword.startsWith("#")
      ? "Область"
      : /^(Функция|Function)$/i.test(keyword)
        ? "Функция"
        : "Процедура";
    // 编辑中可能暂缺结束关键字，BSL 方法不能嵌套。
    if (kind !== "Область") {
      closeMethod(line);
      scope = { name, directive, line, end: count + 1, variables: new Map() };
      directive = "";
      routines.push(scope);
      const opening = text.indexOf("(", match[0].length);
      if (opening >= 0) parameters = readBslParameters(text.slice(opening), line, scope, opening);
    }
    // Keep folds independent of line numbers, even for repeated sibling names.
    const parent = stack.at(-1);
    const path = parent.key + "/" + kind + ":" + name.toLowerCase();
    const number = (occurrences.get(path) || 0) + 1;
    occurrences.set(path, number);
    const item = {
      name,
      line,
      column: prefix.length + 1,
      kind,
      key: path + ":" + number,
      children: [],
    };
    parent.children.push(item);
    stack.push(item);
    methods.push(item);
  }
  const outline = { version, methods, roots: root.children, moduleScope, routines };
  bslOutlines.set(model, outline);
  return outline;
}

const bslSnippets = {
  Процедура: "Процедура ${1:Имя}($2)\n\t$0\nКонецПроцедуры",
  Функция: "Функция ${1:Имя}($2)\n\tВозврат ${3:Неопределено};\nКонецФункции$0",
  Если: "Если ${1:Условие} Тогда\n\t$0\nКонецЕсли;",
  Для: "Для ${1:Индекс} = 1 По ${2:Количество} Цикл\n\t$0\nКонецЦикла;",
  "Для Каждого": "Для Каждого ${1:Элемент} Из ${2:Коллекция} Цикл\n\t$0\nКонецЦикла;",
  Пока: "Пока ${1:Условие} Цикл\n\t$0\nКонецЦикла;",
  Попытка: "Попытка\n\t$1\nИсключение\n\t$0\nКонецПопытки;",
  Сообщить: "Сообщить($1);$0",
  ЗначениеЗаполнено: "ЗначениеЗаполнено($1)$0",
  Запрос: 'Запрос = Новый Запрос;\nЗапрос.Текст = "ВЫБРАТЬ\n|\t$1";\n$0',
};

// BSL collection names are identifiers, not the captions in the configuration tree.
const bslCollections = {
  Справочники: "Catalog",
  Документы: "Document",
  Константы: "Constant",
  Перечисления: "Enum",
  Обработки: "DataProcessor",
  Отчеты: "Report",
  РегистрыСведений: "InformationRegister",
  РегистрыНакопления: "AccumulationRegister",
  РегистрыБухгалтерии: "AccountingRegister",
  РегистрыРасчета: "CalculationRegister",
  ПланыСчетов: "ChartOfAccounts",
  ПланыВидовХарактеристик: "ChartOfCharacteristicTypes",
  ПланыВидовРасчета: "ChartOfCalculationTypes",
  ПланыОбмена: "ExchangePlan",
  БизнесПроцессы: "BusinessProcess",
  Задачи: "Task",
  ЖурналыДокументов: "DocumentJournal",
};

// Ignore comment text, unfinished strings and continuation lines of a BSL string.
function bslCodePrefix(prefix) {
  return !/(?:^\s*\|)|"|\/\//.test(prefix.replace(/"[^"]*"/g, ""));
}

function bslCompletions(model, position, source) {
  const { lineNumber, column } = position;
  const { startColumn } = model.getWordUntilPosition(position);
  const range = new monaco.Range(lineNumber, startColumn, lineNumber, column);
  const before = model.getLineContent(lineNumber).slice(0, startColumn - 1);
  const kinds = monaco.languages.CompletionItemKind;
  const suggestions = [];
  if (!bslCodePrefix(before)) return { suggestions };
  const add = (label, kind, detail) =>
    suggestions.push({ label, kind, detail, insertText: label, range });
  if (before.trimEnd().endsWith(".")) {
    const owner = before.match(/([\p{L}\d_]+)\s*\.$/u)?.[1]?.toLowerCase();
    const collection = Object.keys(bslCollections).find((key) => key.toLowerCase() === owner);
    if (collection) {
      const type = bslCollections[collection];
      for (const item of projects.contextGroup(type, source)) add(item.label, kinds.Field, collection);
    }
    return { suggestions };
  }
  for (const [label, insertText] of Object.entries(bslSnippets)) {
    suggestions.push({
      label,
      kind: kinds.Snippet,
      detail: tr("Шаблон BSL"),
      insertText,
      insertTextRules: monaco.languages.CompletionItemInsertTextRule.InsertAsSnippet,
      range,
    });
  }
  for (const item of bslOutline(model).methods) {
    if (item.kind !== "Область") add(item.name, kinds.Method, tr(item.kind) + " · " + item.line);
  }
  for (const label of Object.keys(bslCollections)) add(label, kinds.Module, tr("Метаданные"));
  for (const label of [
    "Перем",
    "Экспорт",
    "Возврат",
    "ВызватьИсключение",
    "Продолжить",
    "Прервать",
    "Иначе",
    "ИначеЕсли",
    "Тогда",
    "КонецЕсли",
    "КонецЦикла",
    "КонецПроцедуры",
    "КонецФункции",
    "Истина",
    "Ложь",
    "Неопределено",
    "Новый",
    "ЭтотОбъект",
  ])
    add(label, kinds.Keyword, "BSL");
  return { suggestions };
}

// Monaco 在窗口边缘会把两个浮窗放到同一侧。只平移参数提示，保留补全列表的锚点和键盘焦点。
function arrangeParameterHints(instance) {
  let hint, list, layer;
  // Monaco 会吞掉滚轮事件。先让外层受限的窗口滚动，到达边界后再滚动内部文档。
  function scrollHint(event) {
    if (!hint.style.height) return;
    const remaining = hint.scrollHeight - hint.clientHeight - hint.scrollTop;
    if (event.deltaY > 0 ? remaining > 1 : hint.scrollTop > 0) event.stopPropagation();
  }
  function layout() {
    if (!hint) return;
    let translate = "", height = "";
    if (hint.matches(".visible") && list?.matches(".visible") && hint.offsetHeight && list.offsetHeight) {
      const box = list.getBoundingClientRect();
      const gap = 6, width = hint.offsetWidth;
      // offset 坐标不包含上一次的平移，收窄窗口时用内容的原始高度重新选择位置。
      const left = hint.offsetLeft, top = hint.offsetTop;
      const full = hint.style.height ? hint.scrollHeight + 2 : hint.offsetHeight;
      if (left < box.right && left + width > box.left && top < box.bottom && top + full > box.top) {
        const position = instance.getPosition();
        const line = position && instance.getScrolledVisiblePosition(position);
        if (!line) return;
        const row = instance.getDomNode().getBoundingClientRect().top + line.top;
        const below = box.top >= row;
        const aboveEnd = Math.min(row, box.top) - gap;
        const belowStart = Math.max(row + line.height, box.bottom) + gap;
        const aboveSpace = aboveEnd - gap, belowSpace = innerHeight - belowStart - gap;
        const fitsRight = box.right + width + 2 * gap <= innerWidth;
        let x = left, y, size = full;
        if ((below ? aboveSpace : belowSpace) >= full) {
          y = below ? aboveEnd - full : belowStart;
        } else if (fitsRight || box.left >= width + 2 * gap) {
          x = fitsRight ? box.right + gap : box.left - gap - width;
          y = below ? box.top : box.bottom - full;
        } else {
          size = Math.min(full, Math.floor(Math.max(aboveSpace, belowSpace, 1)));
          if (size < full) height = size + "px";
          y = aboveSpace > belowSpace ? aboveEnd - size : belowStart;
        }
        x = Math.max(0, Math.min(innerWidth - width, x));
        y = Math.max(0, Math.min(innerHeight - size, y));
        translate = Math.round(x - left) + "px" + (y === top ? "" : " " + Math.round(y - top) + "px");
      }
    }
    if (hint.style.translate !== translate) hint.style.translate = translate;
    if (hint.style.height !== height) {
      hint.style.height = height;
      hint.style.overflowY = height ? "auto" : "";
    }
  }

  // 仅监听当前模型的浮窗，不扫描代码行。切换模型时 Monaco 会重建浮窗容器。
  const bounds = new ResizeObserver(layout);
  const visibility = new MutationObserver(layout);
  function watchWidgets() {
    visibility.disconnect();
    bounds.disconnect();
    hint?.removeEventListener("wheel", scrollHint, true);
    hint = layer?.querySelector(".parameter-hints-widget");
    hint?.addEventListener("wheel", scrollHint, { capture: true, passive: true });
    list = layer?.querySelector(".suggest-widget");
    for (const widget of [hint, list]) {
      if (!widget) continue;
      visibility.observe(widget, { attributeFilter: ["class", "style"] });
      bounds.observe(widget);
    }
    layout();
  }
  const widgets = new MutationObserver(watchWidgets);
  function watchModel() {
    widgets.disconnect();
    layer = instance.getDomNode()?.querySelector(".overflowingContentWidgets");
    if (layer) widgets.observe(layer, { childList: true });
    watchWidgets();
  }
  instance.onDidChangeModel(watchModel);
  instance.onDidDispose(() => {
    widgets.disconnect();
    visibility.disconnect();
    bounds.disconnect();
    hint?.removeEventListener("wheel", scrollHint, true);
    window.removeEventListener("resize", layout);
  });
  window.addEventListener("resize", layout);
  watchModel();
}

// WebView2 may run out of socket buffers during Monaco startup. The response body
// can also break after fetch resolves. Retry only a local asset, once Monaco is ready.
async function editorAsset(path, read) {
  async function load() {
    const response = await fetch("vendor/" + path);
    if (!response.ok) throw new Error(path + ": HTTP " + response.status);
    return read(response);
  }
  try {
    return await load();
  } catch (error) {
    if (!(error instanceof TypeError || error instanceof SyntaxError)) throw error;
    await monacoReady;
    return load();
  }
}

async function createEditor() {
  const tm = window.vscodetextmate;
  const binary = await editorAsset("vscode-oniguruma/release/onig.wasm", (r) => r.arrayBuffer());
  await onig.loadWASM(binary);
  const reg = new tm.Registry({
    onigLib: Promise.resolve({
      createOnigScanner: (patterns) => new onig.OnigScanner(patterns),
      createOnigString: (s) => new onig.OnigString(s),
    }),
    loadGrammar: async (scope) => {
      const file = scope === "source.bsl" ? "1c" : "1c-query";
      return editorAsset(file + ".tmLanguage.json", (r) => r.json());
    },
  });
  const grammar = await reg.loadGrammar("source.bsl");
  await monacoReady;
  class State {
    constructor(stack = tm.INITIAL) {
      this.stack = stack;
    }
    clone() {
      return new State(this.stack);
    }
    equals(other) {
      return !!other && this.stack.equals(other.stack);
    }
  }
  monaco.languages.register({ id: "bsl", extensions: [".bsl"], aliases: ["BSL"] });
  monaco.languages.setTokensProvider("bsl", {
    getInitialState: () => new State(),
    tokenize(line, s) {
      const result = grammar.tokenizeLine(line, s.stack);
      return {
        endState: new State(result.ruleStack),
        tokens: result.tokens.map((t) => ({
          startIndex: t.startIndex,
          scopes: t.scopes.at(-1),
        })),
      };
    },
  });
  monaco.languages.setLanguageConfiguration("bsl", {
    comments: { lineComment: "//" },
    wordPattern: /[\p{L}\d_]+/gu,
    autoClosingPairs: [
      { open: "(", close: ")", notIn: ["string", "comment"] },
      { open: "[", close: "]", notIn: ["string", "comment"] },
      { open: '"', close: '"', notIn: ["string", "comment"] },
    ],
    brackets: [
      ["(", ")"],
      ["[", "]"],
    ],
    // The code map takes the names of the regions from here. The folds themselves come from folding.js.
    folding: {
      markers: { start: /^\s*#\s*(Область|Region)\s/i, end: /^\s*#\s*(КонецОбласти|EndRegion)/i },
    },
  });
  monaco.languages.registerFoldingRangeProvider("bsl", { provideFoldingRanges: codeFolding.ranges });
  monaco.languages.registerDefinitionProvider("bsl", { provideDefinition: bslContext.definition });
  monaco.editor.registerEditorOpener({ openCodeEditor: bslContext.openDefinition });
  monaco.languages.registerCompletionItemProvider("bsl", {
    triggerCharacters: ["."],
    provideCompletionItems: bslContext.complete,
  });
  monaco.languages.registerHoverProvider("bsl", { provideHover: bslContext.hover });
  monaco.languages.registerDocumentHighlightProvider("bsl", { provideDocumentHighlights: bslContext.highlights });
  monaco.languages.registerSignatureHelpProvider("bsl", {
    signatureHelpTriggerCharacters: ["(", ","],
    provideSignatureHelp: bslContext.signature,
  });
  applyBslAppearance();
  monaco.editor.onDidCreateEditor(arrangeParameterHints);
  editor = monaco.editor.create($("editor"), {
    model: null,
    readOnly: true,
    domReadOnly: true,
    automaticLayout: true,
    theme: document.body.classList.contains("dark") ? "zc-dark" : "zc-light",
    // The IDE settings switch the map on. Blocks instead of letters and a limited width keep long modules fast.
    minimap: { enabled: false, renderCharacters: false, maxColumn: 100, showSlider: "always",
      showMarkSectionHeaders: false, sectionHeaderLetterSpacing: 0 },
    ...bslFontOptions(),
    padding: { top: 10 },
    renderLineHighlight: "all",
    scrollBeyondLastLine: false,
    lineNumbersMinChars: 4,
    folding: true,
    // With the default of 5000 the inner blocks of a long module cannot be folded.
    foldingMaximumRegions: 65000,
    stickyScroll: { enabled: false },
    unicodeHighlight: { ambiguousCharacters: false, nonBasicASCII: false },
    renderWhitespace: "selection",
    smoothScrolling: true,
    mouseWheelZoom: true,
    contextmenu: true,
    fixedOverflowWidgets: true,
    acceptSuggestionOnEnter: "smart",
    wordBasedSuggestions: "off",
    // 切换模块会释放 Monaco 的延迟高亮请求，限制到当前模型。
    occurrencesHighlight: "singleFile",
    suggest: { snippetsPreventQuickSuggestions: false, preview: false },
    scrollbar: { verticalScrollbarSize: 12, horizontalScrollbarSize: 12 },
    links: false,
  });
  moduleEvents.install(editor);
  moduleBorrow.install(editor);
  syntaxHelp.install(editor);
  queryEditor.install(editor);
  formatEditor.install(editor);
  bslLiteral.install(editor);
  editor.addAction({
    id: "one-c.usages", label: tr("Найти использования"), contextMenuGroupId: "navigation",
    contextMenuOrder: 1.5, precondition: "editorLangId == bsl", run: () => usageSearch.start(),
  });
  bslIndents.install(editor);
  codeFolding.install(editor);
  gitBlame.install(editor);
  bslExtract.install(editor);
  if (window.objectCheck) editor.addAction({
    id: "one-c.checkObject",
    label: objectCheck.title,
    run() {
      const target = pathOf(active?.n).reverse().find(objectCheck.available);
      if (target) return objectCheck.run(target);
      status(tr("Выберите объект или форму в навигаторе"));
    },
  });
  editor.onDidChangeModel(bslContext.clearPreview);
  editor.onDidChangeCursorPosition(codeHistory.moved);
  editor.onDidChangeCursorPosition((e) => {
    $("position").textContent = tr("Стр {lineNumber}   Стлб {column}", { lineNumber: (e.position.lineNumber) + "", column: (e.position.column) + "" });
  });
}
const bslColorGroups = {
  background: [tr("Фон редактора")],
  text: [tr("Обычный текст"), "source.bsl"],
  strings: [tr("Строковые литералы"), "string.quoted"],
  variables: [tr("Переменные и параметры"), "variable", "variable.parameter"],
  functions: [tr("Функции и процедуры"), "entity.name.function", "support.function"],
  keywords: [tr("Ключевые слова"), "keyword", "storage", "constant.language"],
  comments: [tr("Комментарии"), "comment"],
  numbers: [tr("Числа"), "constant.numeric"],
  debugLine: [tr("Строка остановки")],
};

function bslDefaultColor(group, theme) {
  const dark = theme === "dark";
  if (group === "debugLine") return dark ? "#314b38" : "#cbe1b1";
  return group === "background" ? (dark ? "#191c22" : "#ffffff") :
    "#" + syntaxPalette[bslColorGroups[group][1]][+dark];
}

function bslFontOptions({ fontFamily, fontSize = 15 } = {}) {
  return { fontFamily: fontFamily ? '"' + fontFamily + '", monospace' : "Consolas, monospace",
    fontSize, lineHeight: Math.round(fontSize * 23 / 15) };
}

const bslFonts = ["Consolas", "Cascadia Mono", "JetBrains Mono", "Fira Code", "Menlo", "DejaVu Sans Mono"];

// The same picture means the same font. document.fonts.check also accepts fonts that the system does not have.
function fontPicture(families) {
  const canvas = document.createElement("canvas");
  canvas.width = 260;
  canvas.height = 40;
  const context = canvas.getContext("2d", { willReadFrequently: true });
  context.font = "24px " + families;
  context.fillText("Щит Qgail 01{}", 4, 28);
  return canvas.toDataURL();
}

function hasFont(name) {
  return ["monospace", "serif"].some(other => fontPicture(`"${name}", ${other}`) !== fontPicture(other));
}

/** The name of the font that draws the text, if it is a known one. */
function actingFont(families) {
  const picture = fontPicture(families);
  // Linux gives Liberation Mono for Courier New.
  return [...bslFonts, "Liberation Mono", "Noto Sans Mono", "Ubuntu Mono", "Monaco", "Courier New", "Courier"]
    .find(name => fontPicture(`"${name}", serif`) === picture);
}

const syntaxPalette = {
  comment: ["23713f", "78b889"],
  keyword: ["c43131", "ff8580"],
  storage: ["bf3030", "ff8580"],
  "keyword.operator": ["633989", "c3a3f8"],
  "keyword.other": ["953969", "f39fcc"],
  "entity.name.section": ["953969", "f39fcc"],
  "entity.name.function": ["6742a2", "d1a2fa"],
  "support.function": ["51419c", "d3b3ff"],
  support: ["106387", "62ccc5"],
  "constant.numeric": ["153abd", "a2cdfa"],
  "constant.language": ["c72c3e", "f59685"],
  "string.quoted": ["8b4800", "f3c478"],
  "keyword.control.sdbl": ["934080", "e893ce"],
  "variable.annotation": ["874086", "eb9fea"],
  "storage.modifier.directive": ["166569", "6cdbcf"],
  "variable.parameter": ["16489c", "a6cdff"],
  variable: ["174390", "c1d6ff"],
  "source.bsl": ["183d96", "cadcff"],
  "source.sdbl": ["1d608c", "96c7ec"],
};

function applyBslAppearance(settings = {}) {
  for (const dark of [false, true]) {
    const theme = dark ? "dark" : "light";
    const overrides = settings.colors?.[theme] || {};
    const palette = Object.fromEntries(Object.entries(syntaxPalette).map(([token, color]) => [token, color[+dark]]));
    for (const [group, color] of Object.entries(overrides)) {
      for (const token of bslColorGroups[group].slice(1)) palette[token] = color.slice(1);
    }
    $("editor").style.setProperty("--debug-line-" + theme, overrides.debugLine || bslDefaultColor("debugLine", theme));
    const background = overrides.background || bslDefaultColor("background", theme);
    monaco.editor.defineTheme(dark ? "zc-dark" : "zc-light", {
      base: dark ? "vs-dark" : "vs",
      inherit: true,
      rules: Object.entries(palette).map(([token, foreground]) => ({ token, foreground })),
      colors: {
        "editorWarning.foreground": dark ? "#ff9bc1" : "#a63d69",
        "editorOverviewRuler.warningForeground": dark ? "#ff9bc1" : "#a63d69",
        "editor.findMatchBackground": dark ? "#14665c" : "#86e8d5",
        "editor.findMatchHighlightBackground": dark ? "#397bff55" : "#397bff33",
        "editorBracketHighlight.foreground1": dark ? "#38e8c6" : "#087870",
        "editor.background": background,
        "editor.foreground": "#" + palette["source.bsl"],
        // Without its own background the map keeps the color of the region names from the previous theme.
        "minimap.background": background,
        "editorLineNumber.foreground": dark ? "#818b9b" : "#97a2af",
        "editor.lineHighlightBackground": dark ? "#222a35" : "#f3f7fc",
        "editor.lineHighlightBorder": dark ? "#4d647e" : "#a9bdd6",
        "editor.selectionBackground": dark ? "#2e3c50" : "#e2ecfa",
        "editor.inactiveSelectionBackground": dark ? "#2a3444" : "#e9eef4",
        "editorLineNumber.activeForeground": dark ? "#b8dbff" : "#2463a2",
      },
    });
  }
  editor?.updateOptions(bslFontOptions(settings));
}

window.editorReady = createEditor();
