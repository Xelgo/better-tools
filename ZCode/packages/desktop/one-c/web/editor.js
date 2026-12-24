const $ = (id) => document.getElementById(id);
let editor;
const monacoReady = new Promise((ok, fail) => {
  require.config({
    paths: { vs: "vendor/monaco-editor/min/vs" },
    "vs/nls": { availableLanguages: { "*": "ru" } },
  });
  require(["vs/editor/editor.main"], ok, fail);
});

// One outline per model revision, shared by the selector, completion and F12.
const bslOutlines = new WeakMap();
const bslDeclaration =
  /^(\s*(?:(?:Асинх|Async)\s+)?(Процедура|Procedure|Функция|Function|#\s*(?:Область|Region))\s+)([\p{L}_][\p{L}\d_]*)/iu;
const bslVarStart = /^\s*(?:Перем|Var)(?=\s|$)/i;
const bslVariable = /(\s*)([\p{L}_][\p{L}\d_]*)(?:\s+(?:Экспорт|Export))?\s*([,;]|$)/iuy;
const bslAssignment = /(?:^|;)\s*([\p{L}_][\p{L}\d_]*)\s*=\s*/gu;
const bslLoop = /(?:^|;)\s*(?:Для\s+(?:Каждого\s+)?|For\s+(?:Each\s+)?)([\p{L}_][\p{L}\d_]*)\s*(?==|\s+(?:Из|In)\s)/giu;
function bslCodeLine(text) {
  return text.replace(/(?:^\s*\|[^"]*(?:""[^"]*)*"?)|"(?:[^"]|"")*"?|(?:\/\/.*$)/g, value => " ".repeat(value.length));
}

function rememberVariable(scope, name, line, column, kind) {
  const key = name.toLowerCase();
  if (!scope.variables.has(key)) scope.variables.set(key, { name, line, column, kind });
}

function readBslParameters(text, line, scope) {
  const code = bslCodeLine(text);
  const end = code.indexOf(")");
  const params = end < 0 ? code : code.slice(0, end);
  for (const match of params.matchAll(/(?:^|[(,])\s*(?:(?:Знач|Val)\s+)?([\p{L}_][\p{L}\d_]*)/giu)) {
    rememberVariable(scope, match[1], line, match.index + match[0].length - match[1].length + 1, "Параметр");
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

window.openHandler = async function openHandler(t, name) {
  const m = t.n.children?.find((n) => n.kind === "bsl");
  if (!m) {
    status("Для этого объекта модуль отсутствует", true);
    return;
  }
  // An explicit jump supersedes the form module's saved cursor and pending highlights.
  if (t.moduleTab) t.moduleTab.view = undefined;
  const tab = await show(m);
  if (active !== tab || !tab?.ready) return;
  const fn = tab.methods.find((x) => normalized(x.name) === normalized(name.split(".").pop()));
  if (fn) window.jumpLine(fn.line, fn.column);
  else status("Обработчик не найден в этом модуле · " + name, true);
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
  let continuingVars = false;
  for (let line = 1, count = model.getLineCount(); line <= count; line++) {
    const text = model.getLineContent(line);
    const startsVars = bslVarStart.test(text);
    if (continuingVars || startsVars) {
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
      if (parameters) {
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
      scope = { line, end: count + 1, variables: new Map() };
      routines.push(scope);
      const opening = text.indexOf("(", match[0].length);
      if (opening >= 0) parameters = readBslParameters(text.slice(opening), line, scope);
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
      detail: "Шаблон BSL",
      insertText,
      insertTextRules: monaco.languages.CompletionItemInsertTextRule.InsertAsSnippet,
      range,
    });
  }
  for (const item of bslOutline(model).methods) {
    if (item.kind !== "Область") add(item.name, kinds.Method, item.kind + " · " + item.line);
  }
  for (const label of Object.keys(bslCollections)) add(label, kinds.Module, "Метаданные");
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

// The closing line of a method, condition or loop is outside its fold, but the cursor there is in this block.
const bslBlockEnd =
  /^\s*(КонецПроцедуры|КонецФункции|КонецЕсли|КонецЦикла|КонецПопытки|EndProcedure|EndFunction|EndIf|EndDo|EndTry)(?![\p{L}\d_])/iu;
// Empty lines, comments, preprocessor lines and lines of a query may stand at any indent.
const bslAnyIndent = /^\s*($|\/\/|\||#)/;

/** The line for the folding commands of the editor, counted from zero as they expect. */
function foldingLine(model, line) {
  if (bslBlockEnd.test(model.getLineContent(line))) {
    const indent = text => text.match(/^\s*/)[0].replace(/\t/g, "    ").length;
    const own = indent(model.getLineContent(line));
    // The nearest line above that is not deeper starts the fold of this block.
    let text;
    do text = model.getLineContent(--line);
    while (line > 1 && (bslAnyIndent.test(text) || indent(text) > own));
  }
  return line - 1;
}

function installFolding(editor) {
  // The same keys as the editor has for these commands.
  const bracket = monaco.KeyMod.CtrlCmd | (/Mac/.test(navigator.platform) ? monaco.KeyMod.Alt : monaco.KeyMod.Shift);
  for (const [id, label, key] of [["fold", "Свернуть блок под курсором", monaco.KeyCode.BracketLeft],
    ["unfold", "Развернуть блок под курсором", monaco.KeyCode.BracketRight]]) {
    editor.addAction({
      id: "one-c." + id, label, keybindings: [bracket | key], keybindingContext: "editorTextFocus",
      run: () => editor.getAction("editor." + id).run({
        selectionLines: editor.getSelections().map(s => foldingLine(editor.getModel(), s.startLineNumber)),
      }),
    });
  }
  const contextMenu = editor.getContribution("editor.contrib.contextmenu");
  // The public API has no submenu, so the items go to the menu registry of the pinned Monaco.
  require(["vs/platform/actions/common/actions", "vs/platform/contextkey/common/contextkey"],
    ({ MenuRegistry, MenuId }, { ContextKeyExpr }) => {
      const submenu = new MenuId("OneCFolding");
      MenuRegistry.appendMenuItem(MenuId.EditorContext, {
        submenu, title: "Сворачивание", group: "2_folding",
        // Only modules of this editor, the menu registry is common to all editors of the page.
        when: ContextKeyExpr.and(ContextKeyExpr.equals("editorId", editor.getId()),
          ContextKeyExpr.equals("editorLangId", "bsl")),
      });
      const items = [
        [editor.getAction("one-c.fold").id, "Свернуть", "fold", "1_block"],
        [editor.getAction("one-c.unfold").id, "Развернуть", "unfold", "1_block"],
        ["editor.foldAll", "Свернуть всё", "foldAll", "2_all"],
        ["editor.unfoldAll", "Развернуть всё", "unfoldAll", "2_all"],
      ];
      items.forEach(([id, title, , group], order) =>
        MenuRegistry.appendMenuItem(submenu, { command: { id, title }, group, order }));
      const settings = new Map(items.map(([id, , setting]) => [id, setting]));
      const monacoKey = contextMenu._keybindingFor.bind(contextMenu);
      // The keys of the IDE settings are handled by the page, the menu of Monaco does not know them.
      contextMenu._keybindingFor = action => {
        if (!settings.has(action.id)) return monacoKey(action);
        // The Russian texts of Monaco write the modifiers in capitals, the IDE does not.
        const label = ideSettings.hint(settings.get(action.id)) ||
          monacoKey(action)?.getLabel().replace(/CTRL|SHIFT|ALT/g, name => name[0] + name.slice(1).toLowerCase());
        return label && { getLabel: () => label };
      };
    });
  // Monaco opens no menu on the line numbers.
  editor.onContextMenu(({ target, event }) => {
    const { GUTTER_LINE_NUMBERS, GUTTER_LINE_DECORATIONS } = monaco.editor.MouseTargetType;
    if (![GUTTER_LINE_NUMBERS, GUTTER_LINE_DECORATIONS].includes(target.type) ||
        editor.getModel()?.getLanguageId() !== "bsl") return;
    if (!editor.getSelections().some(s => s.containsPosition(target.position))) editor.setPosition(target.position);
    editor.focus();
    contextMenu.showContextMenu(event);
  });
}

async function createEditor() {
  const tm = window.vscodetextmate;
  const binary = await fetch("vendor/vscode-oniguruma/release/onig.wasm");
  await onig.loadWASM(await binary.arrayBuffer());
  const reg = new tm.Registry({
    onigLib: Promise.resolve({
      createOnigScanner: (patterns) => new onig.OnigScanner(patterns),
      createOnigString: (s) => new onig.OnigString(s),
    }),
    loadGrammar: async (scope) => {
      const file = scope === "source.bsl" ? "1c" : "1c-query";
      return (await fetch("vendor/" + file + ".tmLanguage.json")).json();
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
    folding: {
      markers: { start: /^\s*#\s*(Область|Region)\s/i, end: /^\s*#\s*(КонецОбласти|EndRegion)/i },
    },
  });
  monaco.languages.registerDefinitionProvider("bsl", { provideDefinition: bslContext.definition });
  monaco.editor.registerEditorOpener({ openCodeEditor: bslContext.openDefinition });
  monaco.languages.registerCompletionItemProvider("bsl", {
    triggerCharacters: ["."],
    provideCompletionItems: bslContext.complete,
  });
  monaco.languages.registerHoverProvider("bsl", { provideHover: bslContext.hover });
  monaco.languages.registerSignatureHelpProvider("bsl", {
    signatureHelpTriggerCharacters: ["(", ","],
    provideSignatureHelp: bslContext.signature,
  });
  const palette = {
    comment: ["29814d", "78b889"],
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
    "string.quoted": ["185db4", "9fc6ff"],
    "keyword.control.sdbl": ["934080", "e893ce"],
    "variable.annotation": ["874086", "eb9fea"],
    "storage.modifier.directive": ["166569", "6cdbcf"],
    "variable.parameter": ["16489c", "a6cdff"],
    variable: ["174390", "c1d6ff"],
    "source.bsl": ["183d96", "cadcff"],
    "source.sdbl": ["1d608c", "96c7ec"],
  };
  for (const dark of [false, true]) {
    monaco.editor.defineTheme(dark ? "zc-dark" : "zc-light", {
      base: dark ? "vs-dark" : "vs",
      inherit: true,
      rules: Object.entries(palette).map(([token, c]) => ({ token, foreground: c[+dark] })),
      colors: {
        "editorWarning.foreground": dark ? "#ff9bc1" : "#a63d69",
        "editorOverviewRuler.warningForeground": dark ? "#ff9bc1" : "#a63d69",
        "editor.findMatchBackground": dark ? "#14665c" : "#86e8d5",
        "editor.findMatchHighlightBackground": dark ? "#397bff55" : "#397bff33",
        "editorBracketHighlight.foreground1": dark ? "#38e8c6" : "#087870",
        "editor.background": dark ? "#191c22" : "#ffffff",
        // Without its own background the map keeps the color of the region names from the previous theme.
        "minimap.background": dark ? "#191c22" : "#ffffff",
        "editorLineNumber.foreground": dark ? "#818b9b" : "#97a2af",
        "editor.lineHighlightBackground": dark ? "#242b36" : "#f3f7fc",
        "editorLineNumber.activeForeground": dark ? "#b8dbff" : "#2463a2",
      },
    });
  }
  editor = monaco.editor.create($("editor"), {
    model: null,
    readOnly: true,
    domReadOnly: true,
    automaticLayout: true,
    theme: document.body.classList.contains("dark") ? "zc-dark" : "zc-light",
    // The IDE settings switch the map on. Blocks instead of letters and a limited width keep long modules fast.
    minimap: { enabled: false, renderCharacters: false, maxColumn: 100, showSlider: "always",
      showMarkSectionHeaders: false, sectionHeaderLetterSpacing: 0 },
    fontFamily: "Consolas, monospace",
    fontSize: 15,
    lineHeight: 23,
    padding: { top: 10 },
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
  installFolding(editor);
  editor.onDidChangeModel(bslContext.clearPreview);
  editor.onDidChangeCursorPosition(codeHistory.moved);
  editor.onDidChangeCursorPosition((e) => {
    $("position").textContent = "Стр " + e.position.lineNumber + "   Стлб " + e.position.column;
  });
}
window.editorReady = createEditor();
