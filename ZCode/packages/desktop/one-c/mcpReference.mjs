// Read-only answers of the MCP adapter. It stays free of the SDK, so tests run it with Node.js alone.
import "./web/syntaxHelpIndex.js";

const { build, ancestors, find, installed } = globalThis.syntaxHelpIndex;
const ARTICLE_LIMIT = 8000;
const LIST_LIMIT = 20;
const IMAGE_LIMIT = 1024 * 1024;
const IMAGE_SIDE = 8000;
const SVG_LIMIT = 20000;
const FORMATS = { jpeg: "jpg", "x-icon": "ico", "svg+xml": "svg" };
const PAGE_ORDER = ["global", "type", "article", ""];
let catalog;

// The input is the inert markup of syntax_help.Article: known tags, one class and escaped text.
export function plain(html) {
  const entities = { "&lt;": "<", "&gt;": ">", "&quot;": '"', "&#x27;": "'", "&amp;": "&" };
  return (
    html
      // The desktop hides these two as well: they repeat the page title.
      .replace(/<(\w+) class="V8SH_(?:title|heading)">.*?<\/\1>/gs, "")
      .replace(/<(pre|\w+(?= class="V8SH_codesample"))\b.*?<\/\1>/gs, (code) =>
        code
          .replaceAll("\r", "")
          .replaceAll("\n", "<br>")
          .replaceAll("\t", "\u00a0".repeat(4))
          .replaceAll(" ", "\u00a0"),
      )
      .replace(/[ \t\r\n]+/g, " ")
      .replace(/<\/t[dh]> ?(?=<t[dh]\b)/g, " | ")
      .replace(/<h1\b[^>]*>/g, "\n# ")
      .replace(/<h[2-4]\b[^>]*>|<p class="V8SH_chapter">/g, "\n## ")
      .replace(/<li\b[^>]*>/g, "\n- ")
      .replace(/<\/?(?:br|p|h[1-4]|pre|div|table|tr|ul|ol|li)\b[^>]*>/g, "\n")
      .replace(/<[^>]*>/g, "")
      .replace(/&(?:lt|gt|quot|amp|#x27);/g, (entity) => entities[entity])
      .split("\n")
      .map((line) => line.replace(/^ /, "").trimEnd().replaceAll("\u00a0", " "))
      .filter(Boolean)
      .join("\n")
  );
}

async function contents(api, requested) {
  const { projects, versions } = await api("workspace");
  if (!versions.length)
    throw Error(
      "На этом компьютере не найдена платформа 1С. Установите 1С:Предприятие 8 с толстым клиентом и перезапустите Better Tools.",
    );
  const wanted = requested ?? projects.find((p) => p.id === "main").version;
  const version = installed(versions, wanted);
  if (!version)
    throw Error(
      `Платформа ${wanted} не установлена. Установите её или передайте version: ${versions.join(", ")}.`,
    );
  if (catalog?.version !== version)
    catalog = build(await api("syntax-help", "Configuration.xml", { version }));
  return catalog;
}

function topic(node) {
  const { id, title, english } = node;
  const path = ancestors(node).map((p) => p.title);
  return { id, title, english: english || undefined, path: path.join(" / ") };
}

function list(nodes, offset) {
  const next = offset + LIST_LIMIT;
  return {
    total: nodes.length,
    topics: nodes.slice(offset, next).map(topic),
    nextOffset: next < nodes.length ? next : null,
  };
}

export async function syntaxHelp(api, { query, id, version: requested, offset = 0 }) {
  if ((query === undefined) === (id === undefined)) throw Error("Укажите query или id.");
  const index = await contents(api, requested);
  const { version } = index;
  let node = index.items[id];
  if (query !== undefined) {
    const { exact, hits } = find(index, query);
    if (!hits.length)
      throw Error(`В справке 1С ${version} ничего не найдено. Проверьте имя или укажите его часть.`);
    const found = exact.length ? exact : hits;
    if (found.length > 1) {
      // A global function or a type is more likely meant than a member of some type.
      if (exact.length)
        found.sort((a, b) => PAGE_ORDER.indexOf(a.page) - PAGE_ORDER.indexOf(b.page));
      return { version, ...list(found, offset) };
    }
    node = found[0];
  }
  if (!node) throw Error(`В справке 1С ${version} нет статьи ${id}. Найдите её заново по query.`);
  const { html } = node.page
    ? await api("syntax-help", "Configuration.xml", { version, page: node.id })
    : {};
  const text = plain(html || "");
  if (!text) {
    if (!node.children.length) throw Error("Статья отсутствует в этой версии справки.");
    return { version, ...topic(node), ...list(node.children, offset) };
  }
  let end = text.length;
  if (end > offset + ARTICLE_LIMIT) {
    const line = text.lastIndexOf("\n", offset + ARTICLE_LIMIT) + 1;
    end = line > offset ? line : offset + ARTICLE_LIMIT;
  }
  return {
    version,
    ...topic(node),
    text: text.slice(offset, end),
    nextOffset: end < text.length ? end : null,
  };
}

function jpegSize(data) {
  let at = 2;
  while (at + 9 <= data.length && data[at] === 0xff) {
    const marker = data[at + 1];
    if (marker === 0xff) {
      at++;
      continue;
    }
    // Every start-of-frame marker except the three tables in the same range.
    if (marker >= 0xc0 && marker <= 0xcf && ![0xc4, 0xc8, 0xcc].includes(marker))
      return [data.readUInt16BE(at + 7), data.readUInt16BE(at + 5)];
    at += 2 + data.readUInt16BE(at + 2);
  }
  return [];
}

// Width and height from the file header. A damaged file gives no size.
function pictureSize(data, format) {
  if (format === "png" && data.length > 24 && data.includes("IEND"))
    return [data.readUInt32BE(16), data.readUInt32BE(20)];
  if (format === "gif" && data.length > 10) return [data.readUInt16LE(6), data.readUInt16LE(8)];
  if (format === "bmp" && data.length > 26)
    return [data.readInt32LE(18), Math.abs(data.readInt32LE(22))];
  if (format === "ico" && data.length > 8) return [data[6] || 256, data[7] || 256];
  return format === "jpg" ? jpegSize(data) : [];
}

function describe({ index, density, theme, interface: view, data: url }) {
  const [head, content] = url.split(",", 2);
  const mimeType = head.slice(5, head.indexOf(";"));
  const type = mimeType.slice(6);
  const format = FORMATS[type] ?? type;
  const data = Buffer.from(content, "base64");
  const [width, height] = pictureSize(data, format);
  const info = { variant: index, density, format, bytes: data.length, width, height };
  if (theme) info.theme = theme;
  if (view) info.interface = view;
  return { info, data, content, mimeType };
}

export function commonPicture(picture, number) {
  if (!picture) throw Error("Нужна общая картинка, например CommonPicture.Имя.");
  if (picture.error) throw Error(picture.error);
  if (!picture.variants.length) throw Error("В общей картинке нет файла.");
  if (number === undefined) return { variants: picture.variants.map((v) => describe(v).info) };
  const variant = picture.variants[number];
  if (!variant) throw Error(`Нет варианта ${number}. Всего вариантов: ${picture.variants.length}.`);
  const { info, data, content, mimeType } = describe(variant);
  if (info.format === "svg") {
    const svg = data.toString("utf8");
    if (svg.length > SVG_LIMIT)
      throw Error(`Файл SVG больше ${SVG_LIMIT} знаков. Откройте картинку в IDE.`);
    return { ...info, svg };
  }
  // Model APIs reject other formats, and one bad image makes the whole dialogue fail.
  if (!["png", "jpg", "gif"].includes(info.format))
    throw Error(
      `Формат ${info.format.toUpperCase()} не передаётся агенту, доступны PNG, JPG, GIF и SVG. Откройте картинку в IDE.`,
    );
  if (!info.width || !info.height) throw Error("Файл картинки повреждён.");
  if (data.length > IMAGE_LIMIT || Math.max(info.width, info.height) > IMAGE_SIDE)
    throw Error(
      `Вариант больше 1 МБ или ${IMAGE_SIDE} пикселей по стороне. Выберите другой вариант или откройте картинку в IDE.`,
    );
  return { ...info, imageContent: [{ type: "image", data: content, mimeType }] };
}
