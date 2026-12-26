// Run with node tests/check_language_windows.cjs. No browser or installed packages needed.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const web = path.resolve(__dirname, "../ZCode/packages/desktop/one-c/web");
const read = name => fs.readFileSync(path.join(web, name), "utf8");

function page(lang) {
  const document = {
    documentElement: { lang, dataset: {} },
    getElementById: id => id === "translations" && { textContent: read("locale/en.json") },
    body: { classList: { toggle() {} } },
  };
  const context = vm.createContext({
    document, kindNames: {}, dataEditors: {}, $: () => ({}), matchMedia: () => ({ addEventListener() {} }),
  });
  context.window = context;
  context.oneCLanguage = value => { context.menuLanguage = value; };
  for (const file of ["theme", "oneCColors", "workspaceActions", "metadata", "formCommon", "queryModel", "querySyntax", "tabs", "scheduledJobs"]) {
    vm.runInContext(read(file + ".js"), context, { filename: file + ".js" });
  }
  assert.equal(context.menuLanguage, lang);
  return context;
}

for (const lang of ["ru", "en"]) {
  const en = lang === "en";
  const { tr, metadataTools, kindNames, workspaceActions, oneCColors, formHandler, querySyntax, tabCaption, scheduledJobs } = page(lang);
  metadataTools.init({ kinds: { Catalog: "Справочник" } });
  assert.equal(metadataTools.title("Catalog"), en ? "Catalog" : "Справочник");
  assert.equal(kindNames.Catalog, "Справочник");
  assert.equal(kindNames.Form, "Форма");
  const { metadataLabel } = workspaceActions({});
  assert.equal(metadataLabel({ kind: "group", label: "Справочники" }), en ? "Catalogs" : "Справочники");
  assert.equal(metadataLabel({ kind: "Catalog", label: "Справочники" }), "Справочники");
  const moduleTab = { n: { kind: "bsl", label: "Модуль объекта", parent: { label: "Форма" } },
    mode: "bsl", title: "Модуль объекта · Форма" };
  assert.equal(tabCaption(moduleTab), en ? "Object module · Форма" : "Модуль объекта · Форма");
  assert.equal(moduleTab.title, "Модуль объекта · Форма");
  assert.equal(tabCaption({ ...moduleTab, n: { kind: "Form", parent: {} } }), moduleTab.title);
  const color = oneCColors.resolve("ЦветаСтиля.ЦветФонаФормы");
  assert.equal(color.label, en ? "Form background" : "Фон формы");
  assert.equal(color, oneCColors.resolve("Фон формы"));
  assert.equal(color, oneCColors.resolve("StyleColors.FormBackColor"));
  assert.equal(color.hex, "#FCFAEB");
  const form = { eventTargets: {}, borrowed: true, events: [{ event: "Open", name: "ПриОткрытии" }] };
  assert.equal(formHandler.generated(form, { event: "Open" }), "ПриОткрытииПосле");
  assert.throws(() => formHandler.generated(form, { event: "Absent" }),
    en ? /Event unavailable for this form/ : /Событие недоступно для этой формы/);
  assert.equal(tr("с", {}, "from"), en ? "from" : "с");
  assert.equal(tr("с"), en ? "s" : "с");
  const schedule = scheduledJobs.property({ doc: { schedule: { value: {
    DaysRepeatPeriod: 1, WeekDays: [1], Months: [1, 3], DetailedDailySchedules: [],
  } } } });
  assert.equal(schedule.group, "Основные");
  assert.equal(schedule.label, en ? "Schedule" : "Расписание");
  assert.ok(schedule.value.includes(en ? "January, March" : "январь, март"));
  assert.equal(tr("Поведение"), en ? "Behavior" : "Поведение");
  assert.equal(oneCColors.resolve("StyleColors.BorderColor").label, en ? "Border color" : "Рамка");
  const other = querySyntax.expressions().find(g => g.items.some(i => i.label === "СГРУППИРОВАНОПО"));
  assert.equal(other.title, en ? "Other" : "Прочее");
  assert.equal(querySyntax.clauses.category, "Запрос");
  assert.equal(tr(querySyntax.clauses.category), en ? "Query" : "Запрос");
  assert.equal(querySyntax.clauses.items[0].label, "ВЫБРАТЬ");
  assert.deepEqual([0, 1, 2, 11, 21].map(n => tr.n(n, "байт|байт|байт")),
    en ? ["bytes", "byte", "bytes", "bytes", "bytes"] : Array(5).fill("байт"));
  if (!en) assert.deepEqual([1, 2, 11, 21].map(n => tr.n(n, "файл|файла|файлов")),
    ["файл", "файла", "файлов", "файл"]);
}

// Report new literal captions for review. A match can also be a sample, code or data.
const output = /(?:\.(?:textContent|innerText|innerHTML|title|placeholder|ariaLabel)\s*=\s*|\b(?:ask|status|alert|Error|showError)\(\s*|setAttribute\(["'](?:aria-label|title|placeholder)["'],\s*)["'\x60][^"'\x60]*[а-яё]/i;
for (const file of fs.readdirSync(web).filter(name => name.endsWith(".js"))) {
  read(file).split(/\r?\n/).forEach((line, i) => {
    if (output.test(line)) console.log(file + ":" + (i + 1), line.trim());
  });
}
