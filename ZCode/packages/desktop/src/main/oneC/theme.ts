import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";

export function themeChoice(value: unknown) {
  return value === "light" || value === "dark" ? value : "system";
}

/** The window opens before the reader starts, so its first color comes from the saved choice directly. */
function preference(folder: string, key: string) {
  try {
    const settings = join(folder, ".BetterTools");
    const read = (...path: string[]) => JSON.parse(readFileSync(join(settings, ...path), "utf8"));
    const { storageId } = read("workspace-id.json");
    if (!/^[a-f0-9]{32}$/.test(storageId)) return "system";
    if (key === "language" && !existsSync(join(settings, storageId, "language.json"))) return "ru";
    return read(storageId, key + ".json")[key];
  } catch {
    return "system";
  }
}

export function savedTheme(folder: string) {
  return themeChoice(preference(folder, "theme"));
}

export function savedLanguage(folder: string | undefined, system: string) {
  const value = folder && preference(folder, "language");
  return value === "ru" || value === "en" ? value : /^ru(-|$)/i.test(system) ? "ru" : "en";
}
