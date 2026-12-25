import { readFileSync } from "node:fs";
import { join } from "node:path";

export function themeChoice(value: unknown) {
  return value === "light" || value === "dark" ? value : "system";
}

/** The window opens before the reader starts, so its first color comes from the saved settings directly. */
export function savedTheme(folder: string) {
  try {
    const settings = join(folder, ".BetterTools");
    const read = (...path: string[]) => JSON.parse(readFileSync(join(settings, ...path), "utf8"));
    const { storageId } = read("workspace-id.json");
    if (!/^[a-f0-9]{32}$/.test(storageId)) return "system";
    return themeChoice(read(storageId, "ide-settings.json").theme);
  } catch {
    return "system";
  }
}
