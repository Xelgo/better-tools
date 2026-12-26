import { setTimeout as delay } from "node:timers/promises";
import { z } from "zod";
import { api } from "./mcpReader.mjs";

const id = z.string().min(1);
const waitSeconds = z.int().min(0).max(20).default(5);
const request = (action, args) => api("workspace", undefined, { op: "databaseDump", action, ...args });

async function result(action, { waitSeconds, ...args }) {
  const until = Date.now() + waitSeconds * 1000;
  let job = await request(action, args);
  while (job.state === "running" && Date.now() < until) {
    await delay(Math.min(400, until - Date.now()));
    job = await request("status", { operationId: job.operationId });
  }
  if (job.state === "running") job.next = "get_configuration_dump";
  return job;
}

export function registerDumpTools(tool) {
  tool(
    "dump_configuration",
    "По поручению пользователя выгрузить CF или CFE непосредственно из выбранной привязанной ИБ в рабочий bin проекта. Для расширения выберите его как projectName, а applicationId возьмите у связанной конфигурации в list_projects. При нескольких приложениях applicationId обязателен. При running опрашивайте get_configuration_dump. При done возвращается полный path опубликованного файла, при error смотрите message.",
    { projectName: id, projectId: id.optional(), applicationId: id.optional(), waitSeconds },
    (args) => result("start", args),
    false,
  );
  tool(
    "get_configuration_dump",
    "Статус и этапы выгрузки CF или CFE по operationId из dump_configuration. Полный path доступен после успешной публикации (done).",
    { operationId: id, waitSeconds },
    (args) => result("status", args),
    false,
  );
}
