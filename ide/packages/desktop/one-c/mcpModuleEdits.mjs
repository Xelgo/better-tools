import { z } from "zod";
import { editSource } from "./mcpModules.mjs";

export const writeOptions = {
  revision: z.string().min(1).describe("Версия из read_module_source. При конфликте перечитайте модуль и сверьте tabs."),
  check: z.boolean().optional().describe(
    "После записи вернуть saved=true и check. В diagnostics до 100 замечаний и около 20 000 знаков. При baseline=true сначала идут новые замечания по всему модулю (new=true), затем остальные на изменённых строках (changed=true), потом старые ошибки вне правки. При baseline=false сравнения нет. В список входят замечания на изменённых строках, ошибки, предупреждения и сообщения info о возможных ошибках компиляции по всему модулю. Для повторов lines содержит пары [строка, колонка]. В total число замечаний, в shown — сколько показано, в hiddenBySeverity — сколько скрыто по уровням. Скрытые new и changed учитываются в hiddenNew и hiddenChanged. При обеих метках замечание входит в оба счётчика, в hidden — один раз. Полный список даёт check_module. Если check.state отличается от checked, см. check.message. Повторяйте только проверку.",
  ),
};

export function registerModuleEdits(tool, api, moduleAddress) {
  const fragment = z.strictObject({
    oldText: z.string().describe("Непустой фрагмент с точными отступами. Разделяйте строки LF."),
    newText: z.string(),
    method: z.string().optional(),
    all: z.boolean().optional(),
  });
  const lines = z.strictObject({
    startLine: z.int(),
    endLine: z.int(),
    newText: z.string().describe("Строки с разделителем LF. Пустая строка удаляет диапазон."),
  });
  const edit = z.union([fragment, lines], {
    error: ({ input }) => input && Object.hasOwn(input, "all") && typeof input.all !== "boolean"
      ? "Передайте all как true или false без кавычек."
      : "Передайте newText и либо oldText, либо обе границы startLine и endLine.",
  });
  tool(
    "edit_module_source",
    'Записать до 50 непересекающихся правок одной revision из read_module_source. oldText задаёт одно точное совпадение, method ограничивает поиск, all=true заменяет все. Для целых строк укажите startLine и endLine с единицы включительно. Вставка перед N — N и N−1. Ответ содержит revision, edits[].count и первые 20 диапазонов в ranges. Запись может заменить черновик (Ctrl+Z). Пример {"projectName":"Учёт","modulePath":"CommonModules/Расчёты/Ext/Module.bsl","revision":"…","edits":[{"oldText":"Цена = 1;","newText":"Цена = 2;"}],"check":true}.',
    { ...moduleAddress, ...writeOptions, edits: z.array(edit).min(1).max(50) },
    (args) => editSource(api, args),
    false,
  );
}
