// Saved BSL only. Resolve project names without asking the IDE to enumerate modules.
import { z } from "zod";
import { findProjectByName, moduleTabs } from "./mcpCheck.mjs";

export function registerMethodTools(tool, api, modulePath, page) {
  const projectName = z.string().min(1);
  const run = (action) => async ({ projectName, ...args }) => {
    const { prefix, kind } = findProjectByName(await api("module-projects"), projectName);
    const reply = await api("methods", prefix + "Configuration.xml", { action, ...args });
    for (const item of reply.items ?? []) {
      if (item.tabs) item.tabs = moduleTabs(item.tabs);
    }
    return { project: kind, projectName, ...reply };
  };

  tool(
    "search_methods",
    'Ищет объявления BSL в сохранённых модулях одного проекта без учёта регистра. Сначала точные совпадения, затем по части имени. Для расширения укажите его projectName. Передайте nextOffset как offset, а путь, имя и revision — в read_methods. Пример: {"projectName":"Учёт","query":"Печать","exportOnly":true}.',
    {
      projectName,
      query: z.string().trim().min(1),
      match: z.enum(["contains", "exact"]).default("contains"),
      modulePath: modulePath.optional(),
      exportOnly: z.boolean().default(false),
      ...page,
    },
    run("search"),
    false,
    { readOnlyHint: true },
  );
  tool(
    "read_methods",
    'Читает целиком сохранённые методы BSL с директивами и аннотациями. До 20 модулей, 50 имён и 128 КиБ на ответ. Для комментария над методом укажите includeDocumentation=true. Пример: {"projectName":"Учёт","items":[{"modulePath":"CommonModules/Отчёты/Ext/Module.bsl","methods":["Печать","Итоги"]}]}.',
    {
      projectName,
      items: z.array(z.strictObject({
        modulePath: modulePath.max(1024),
        methods: z.array(z.string().trim().min(1).max(128)).min(1).max(50),
        revision: z.string().min(1).optional(),
      })).min(1).max(20).refine((items) => items.reduce((n, item) => n + item.methods.length, 0) <= 50),
      includeDocumentation: z.boolean().default(false),
    },
    run("read"),
    false,
    { readOnlyHint: true },
  );
}
