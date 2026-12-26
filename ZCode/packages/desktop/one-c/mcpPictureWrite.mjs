import { z } from "zod";
import { changedProject } from "./mcpModules.mjs";

const revision = z.string().regex(/^[a-f0-9]{64}$/);
const base64Limit = 4 * Math.ceil((16 * 1024 * 1024) / 3);

function state(fqn, doc) {
  if (!doc.picture) throw Error("Обновите службу Better Tools для записи общей картинки.");
  if (doc.picture.error) throw Error(doc.picture.error);
  return {
    fqn,
    revision: doc.revision,
    pictureRevision: doc.picture.revision,
    hasImage: doc.picture.variants.length > 0,
    archive: doc.picture.archive,
    readOnly: !doc.support,
  };
}

export function registerPictureWriteTool(tool, resolve) {
  tool(
    "set_common_picture",
    "Загрузить или заменить одно изображение в существующей общей картинке конфигурации или расширения. Сначала вызовите только с projectName и fqn, чтобы получить revision и pictureRevision даже для пустой картинки. Затем передайте обе ревизии и imageBase64. Для набора вариантов используется редактор IDE.",
    {
      fqn: z.string().max(1024).regex(/^CommonPicture\.[\p{L}_][\p{L}\p{N}_]*$/u),
      revision: revision.optional().describe("Ревизия XML из вызова без изображения."),
      pictureRevision: revision.optional().describe("Ревизия ресурса из вызова без изображения."),
      imageBase64: z.string().min(1).max(base64Limit).optional()
        .describe("Байты PNG, JPG, GIF, BMP, ICO или SVG до 16 МиБ в стандартном Base64 без префикса."),
    },
    async ({ fqn, revision, pictureRevision, imageBase64 }, project) => {
      if (imageBase64 === undefined ? revision !== undefined || pictureRevision !== undefined : !revision || !pictureRevision)
        throw Error("Для записи передайте imageBase64, revision и pictureRevision вместе.");
      const { api } = project;
      const { path, doc } = await resolve(await api("metadata"), fqn, project);
      const current = state(fqn, doc);
      if (imageBase64 === undefined) return current;
      if (current.archive) throw Error("Это набор вариантов. Замените нужный вариант в редакторе IDE.");
      const saved = await api("save", path, {
        revision,
        changes: {},
        picture: {
          revision: pictureRevision,
          variants: [{ density: "ldpi", data: "data:;base64," + imageBase64 }],
        },
      });
      return state(fqn, saved);
    },
    changedProject,
  );
}
