// The model also runs on its own, without the IDE page and its dictionary.
window.tr ??= (text, values) => values ? text.replace(/\{(\w+)\}/g, (_, key) => values[key]) : text;
window.formatModel = (() => {
  // Order of the parameters in a new string, independent of the order of edits.
  const aliases = {
    Л: "L",
    ЧЦ: "ND",
    ЧДЦ: "NFD",
    ЧС: "NS",
    ЧРД: "NDS",
    ЧРГ: "NGS",
    ЧН: "NZ",
    ЧВН: "NLZ",
    ЧГ: "NG",
    ЧО: "NN",
    ЧФ: "NF",
    ДФ: "DF",
    ДЛФ: "DLF",
    ДП: "DE",
    БЛ: "BF",
    БИ: "BT",
  };
  const keys = Object.keys(aliases);
  const names = new Map(
    keys.flatMap((k) => [
      [k, k],
      [aliases[k], k],
    ]),
  );
  const local = new Map([
    ["Д", "D"],
    ["ДД", "DD"],
    ["В", "T"],
    ["ДВ", "DT"],
    ["ДДВ", "DDT"],
  ]);

  function parse(text) {
    const entries = [];
    const values = Object.create(null);
    const token =
      /([\p{L}_][\p{L}\d_]*)\s*=\s*(?:'((?:[^']|'')*)'\s*|"((?:[^"]|"")*)"\s*|([^;'"=\s][^;'"=]*|))(?:;|$)/uy;
    let pos = 0;
    while (pos < text.length) {
      if (/[\s;]/.test(text[pos])) {
        pos++;
        continue;
      }
      token.lastIndex = pos;
      const match = token.exec(text);
      if (!match)
        return { error: tr("Проверьте знак «=», кавычки и разделители у позиции {pos}", { pos: (pos + 1) + "" }) };
      const [, name, single, double, plain] = match;
      const key = names.get(name.toUpperCase());
      const value = single?.replaceAll("''", "'") ?? double?.replaceAll('""', '"') ?? plain.trim();
      if (key) {
        if (key in values) return { error: tr("Параметр {key} указан дважды", { key: (key) + "" }) };
        values[key] = value;
      }
      entries.push({ name, key, value, raw: match[0].replace(/;$/, "").trim() });
      pos = token.lastIndex;
    }
    return { entries, values };
  }

  function change(parsed, key, value) {
    const list = parsed.entries.slice();
    const index = list.findIndex((e) => e.key === key);
    const english =
      list.some((e) => e.key) &&
      list.every((e) => !e.key || e.name.toUpperCase() === aliases[e.key]);
    const name = list[index]?.name ?? (english ? aliases[key] : key);
    if (index >= 0) list.splice(index, 1);
    if (value !== null) {
      const quoted = /[\s;='"]/u.test(value) ? "'" + value.replaceAll("'", "''") + "'" : value;
      const next = list.findIndex((e) => keys.indexOf(e.key) > keys.indexOf(key));
      list.splice(index >= 0 ? index : next < 0 ? list.length : next, 0, {
        raw: name + "=" + quoted,
      });
    }
    return list.map((e) => e.raw).join("; ");
  }

  function validate(v) {
    for (const key of ["ЧЦ", "ЧДЦ", "ЧС"]) {
      if (
        key in v &&
        (!/^-?\d+$/.test(v[key]) || +v[key] < (key === "ЧС" ? -38 : 0) || +v[key] > 38)
      )
        return tr("{key} — укажите целое число от {value} до 38", { key: (key) + "", value: (key === "ЧС" ? "−38" : "0") + "" });
    }
    if (+v.ЧЦ && +v.ЧДЦ > +v.ЧЦ) return tr("Точность больше общей длины числа");
    if ("ЧО" in v && !/^[0-4]$/.test(v.ЧО)) return tr("ЧО — выберите код от 0 до 4");
    if ("ЧГ" in v && !/^\d+(?:\s*,\s*\d+)*$/.test(v.ЧГ))
      return tr("ЧГ — введите размеры групп через запятую");
    for (const k of ["ЧРД", "ЧРГ"])
      if (Array.from(v[k] || "").length > 1) return tr("{k} — нужен один символ", { k: (k) + "" });
    if ("ДЛФ" in v && !/^(?:D|DD|T|DT|DDT|Д|ДД|В|ДВ|ДДВ)$/i.test(v.ДЛФ))
      return tr("ДЛФ — выберите локальный формат");
    return "";
  }

  // Format-string quoting and literal text inside a number/date pattern are two distinct levels.
  function template(pattern, token, render) {
    return pattern.replace(
      token,
      (part, single, double) =>
        single?.replaceAll("''", "'") ?? double?.replaceAll('""', '"') ?? render(part),
    );
  }

  function group(digits, spec, separator) {
    const [first, repeat] = spec.split(",").map(Number);
    if (!first || digits.length <= first) return digits;
    const parts = [digits.slice(-first)];
    let end = digits.length - first;
    const step = repeat === undefined ? end : repeat || first;
    while (end > 0) {
      parts.unshift(digits.slice(Math.max(end - step, 0), end));
      end -= step;
    }
    return parts.join(separator);
  }

  function number(input, v, locale) {
    const source = input.replace(/\s/g, "").replace(",", ".");
    if (!/^[+-]?(?:\d+(?:\.\d*)?|\.\d+)$/.test(source))
      throw new Error(tr("Введите число для примера"));
    const [whole, fraction = ""] = source.replace(/^[+-]/, "").split(".");
    const digits = whole + fraction;
    if (digits.length > 38) throw new Error(tr("В примере допустимо до 38 цифр"));
    const scale = fraction.length + (+v.ЧС || 0);
    const size = +v.ЧЦ || 0;
    const precision = "ЧДЦ" in v ? +v.ЧДЦ : size ? 0 : Math.max(0, scale);
    // Integer arithmetic keeps 1C's decimal midpoint rule even for 38-digit values.
    const divisor = 10n ** BigInt(Math.max(0, scale - precision));
    const coefficient = BigInt(digits) * 10n ** BigInt(Math.max(0, precision - scale));
    const rounded = (coefficient + divisor / 2n) / divisor;
    // ЧН applies to the original zero, even when a small nonzero value displays as 0,00.
    if (coefficient === 0n && v.ЧН !== "") return v.ЧН ?? "";
    let raw = String(rounded).padStart(precision + 1, "0");
    if (size && rounded >= 10n ** BigInt(size)) raw = "9".repeat(size).padStart(precision + 1, "0");
    let integer = raw.slice(0, raw.length - precision);
    let tail = raw.slice(raw.length - precision);
    if (!("ЧДЦ" in v)) tail = tail.replace(/0+$/, "");
    if ("ЧВН" in v && size) integer = integer.padStart(size - precision, "0");
    const parts = new Intl.NumberFormat(locale).formatToParts(123456789.1);
    const symbol = (key) => parts.find((p) => p.type === key)?.value;
    const grouping =
      parts.filter((p) => p.type === "integer").at(-2)?.value.length === 2 ? "3,2" : "3,0";
    const separator = v.ЧРГ === "" ? "\u00a0" : (v.ЧРГ ?? symbol("group") ?? "\u00a0");
    let text = group(integer, v.ЧГ ?? grouping, separator);
    if (tail) text += (v.ЧРД || symbol("decimal") || ",") + tail;
    if (rounded && source[0] === "-")
      text = ["(" + text + ")", "-" + text, "- " + text, text + "-", text + " -"][v.ЧО ?? 1];
    return v.ЧФ ? template(v.ЧФ, /'((?:[^']|'')*)'|"((?:[^"]|"")*)"|[ЧN]/g, () => text) : text;
  }

  const pad = (n) => String(n).padStart(2, "0");
  const dateTokens =
    /'((?:[^']|'')*)'|"((?:[^"]|"")*)"|d{1,4}|д{1,4}|M{1,4}|М{1,4}|yyyy|гггг|yy?|гг?|[кq]|H{1,2}|Ч{1,2}|h{1,2}|ч{1,2}|m{1,2}|м{1,2}|s{1,2}|с{1,2}|tt|вв/g;
  function dateMask(format, components) {
    // 空值只保留分隔符和文字，日期部分由绑定类型或显式编辑格式决定。
    const values = parse(format || "").values;
    if (values?.ДФ) return template(values.ДФ, dateTokens, (token) => " ".repeat(token.length));
    const code = values?.ДЛФ?.toUpperCase() || components;
    const style = local.get(code) || code;
    return [style.startsWith("D") && "  .  .    ", style.endsWith("T") && "  :  :  "]
      .filter(Boolean).join(" ");
  }
  function date(input, v, locale) {
    const match = /^(\d{4})-(\d\d)-(\d\d)T(\d\d):(\d\d)(?::(\d\d))?$/.exec(
      input || "0001-01-01T00:00:00",
    );
    if (!match) throw new Error(tr("Проверьте дату примера"));
    // datetime-local 在整分钟省略秒，不能把缺少的分组转换成 NaN。
    const [year, month, day, hour, minute, second] = match
      .slice(1)
      .map((part) => Number(part ?? 0));
    if (year === 1 && month === 1 && day === 1 && !hour && !minute && !second && v.ДП !== "")
      return v.ДП ?? "";
    const d = new Date(0);
    d.setUTCFullYear(year, month - 1, day);
    d.setUTCHours(hour, minute, second);
    const formatter = (options) =>
      new Intl.DateTimeFormat(locale, { timeZone: "UTC", calendar: "gregory", ...options });
    const ru = /^ru(?:-|$)/i.test(locale);
    if (!v.ДФ) {
      const code = v.ДЛФ?.toUpperCase() || "DT";
      const style = local.get(code) || code;
      const fields = [];
      if (style.startsWith("D")) {
        if (ru && !style.startsWith("DD"))
          fields.push(pad(day) + "." + pad(month) + "." + match[1]);
        else
          fields.push(
            formatter({ dateStyle: style.startsWith("DD") ? "long" : "short" }).format(d),
          );
      }
      if (style.endsWith("T")) fields.push(formatter({ timeStyle: "medium" }).format(d));
      return fields.join(" ");
    }
    const withDay = Array.from(v.ДФ.matchAll(dateTokens)).some((m) => /^(?:dd?|дд?)$/.test(m[0]));
    const part = (type, options) =>
      formatter(options)
        .formatToParts(d)
        .find((p) => p.type === type)?.value || "";
    const letters = { д: "d", М: "M", г: "y", к: "q", Ч: "H", ч: "h", м: "m", с: "s", в: "t" };
    return template(v.ДФ, dateTokens, (token) => {
      const c = letters[token[0]] || token[0];
      const n = token.length;
      if (c === "d" && n > 2) return formatter({ weekday: n === 3 ? "short" : "long" }).format(d);
      if (c === "M" && n > 2)
        return part("month", {
          month: n === 3 ? "short" : "long",
          day: withDay ? "numeric" : undefined,
        });
      if (c === "t") return part("dayPeriod", { hour: "numeric", hour12: true });
      if (c === "y" && n === 4) return match[1];
      const value = {
        d: day,
        M: month,
        y: year % 100,
        q: Math.ceil(month / 3),
        H: hour,
        h: hour % 12 || 12,
        m: minute,
        s: second,
      }[c];
      return n === 2 ? pad(value) : String(value);
    });
  }

  function preview(type, input, v) {
    const locale = (v.Л || "ru_RU").replaceAll("_", "-");
    if (type === "bool") return input === "true" ? (v.БИ ?? "Да") : (v.БЛ ?? "Нет");
    if (type === "date") return date(input, v, locale);
    return number(input, v, locale);
  }
  return { parse, change, validate, preview, dateMask, aliases };
})();
