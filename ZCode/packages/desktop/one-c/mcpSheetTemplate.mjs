import { z } from "zod";
import { changedObjectProject, objectProject } from "./mcpModules.mjs";

const row = z.int().min(1).max(100000);
const column = z.int().min(1).max(16384);
const name = z.string().min(1).max(128);
const window = z.strictObject({ row, column, endRow: row, endColumn: column });
const operation = z.discriminatedUnion("op", [
  z.strictObject({
    op: z.literal("setCell"),
    row,
    column,
    type: z.enum(["Text", "Parameter", "Template"]).optional(),
    value: z.string().max(65535).optional(),
    numberFormat: z.string().min(1).max(1024).optional(),
  }),
  z.strictObject({
    op: z.literal("addArea"),
    name,
    row: row.optional(),
    endRow: row.optional(),
    column: column.optional(),
    endColumn: column.optional(),
    grid: z.string().max(128).optional(),
  }),
  z.strictObject({ op: z.literal("renameArea"), name, newName: name }),
  z.strictObject({ op: z.literal("removeArea"), name }),
]);

export function registerSheetTemplateTools(tool, { fqn, resolve }) {
  async function template(address, project) {
    if (project.external || project.externalFolder)
      throw Error("Откройте табличный макет внешнего отчёта или обработки в IDE. В MCP выберите конфигурацию или расширение из list_projects.");
    if (!/^(?:CommonTemplate\.[^.]+|.+\.Template\.[^.]+)$/u.test(address))
      throw Error("Укажите CommonTemplate.Имя или, например, Document.Имя.Template.Печать.");
    const { path, kind } = await resolve(await project.api("metadata"), address, project);
    if (!["Template", "CommonTemplate"].includes(kind)) throw Error("Нужен макет табличного документа.");
    return path.slice(0, -4) + "/Ext/Template.xml";
  }

  tool(
    "read_sheet_template",
    "Прочитать табличный макет SpreadsheetDocument по fqn. Координаты с 1, границы включены. По умолчанию R1C1–R10C10; в ответе только сохранённые ячейки. Запрашивайте до 256 ячеек и до 262144 как произведение числа ячеек на textLimit. valueLength или numberFormatLength означает сокращённое поле. areas.nextOffset передайте как areaOffset. Для СКД используйте read_dcs.",
    {
      fqn,
      range: window.optional(),
      areaOffset: z.int().nonnegative().max(2147483647).optional(),
      areaLimit: z.int().min(1).max(100).optional(),
      textLimit: z.int().min(1).max(65535).optional(),
    },
    async ({ fqn: address, range, areaOffset, areaLimit, textLimit }, project) => {
      const path = await template(address, project);
      return { fqn: address, ...(await project.api("document", path, { range, areaOffset, areaLimit, textLimit })) };
    },
    objectProject,
  );

  tool(
    "edit_sheet_template",
    'Сохранить одним пакетом до 100 операций по revision из read_sheet_template. setCell и addArea расширяют сетку до нужных координат в пределах 180000 позиций ячеек, включая пустые. setCell задаёт value с type (Text, Parameter или Template) и/или numberFormat (например, "ЧДЦ=2"). Для Parameter передайте имя без скобок. addArea принимает строки, колонки или прямоугольник, endRow/endColumn по умолчанию равны началу. Для нестандартной сетки укажите grid из чтения. renameArea и removeArea находят область исходной ревизии по имени. Повторные адреса и имена отклоняются. При ошибке запись не выполняется.',
    { fqn, revision: z.string().regex(/^[a-f0-9]{64}$/), operations: z.array(operation).min(1).max(100) },
    async ({ fqn: address, revision, operations }, project) => {
      const path = await template(address, project);
      return { fqn: address, ...(await project.api("save", path, { revision, sheetChanges: operations })) };
    },
    changedObjectProject,
  );
}
