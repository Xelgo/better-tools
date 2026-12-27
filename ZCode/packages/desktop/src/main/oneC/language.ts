import { readFileSync } from "node:fs";
import { join } from "node:path";

let words: Record<string, string> | undefined;

// Each process uses the bundled reader dictionary. Capture the language before starting async work.
export function translator(folder: string, language: string) {
  return function tr(text: string, values?: Record<string, string | number>, meaning?: string): string {
    if (language === "en") {
      words ??= JSON.parse(readFileSync(join(folder, "locale", "en.json"), "utf8"));
      const key = meaning ? text + "\u0004" + meaning : text;
      if (words && Object.hasOwn(words, key)) text = words[key] ?? text;
    }
    return values ? text.replace(/\{(\w+)\}/g, (_, name) => String(values[name])) : text;
  };
}
