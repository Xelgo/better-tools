window.bslLiteral = (() => {
  // 续行之间的 BSL 注释不属于字符串，保留原文和后面一行的位置。
  function decode(raw) {
    const lines = [], comments = [];
    for (const line of raw.split(/\r?\n/)) {
      const part = line.trimStart();
      if (lines.length && (!part || part.startsWith("//")))
        comments.push({ before: lines.length, line });
      else lines.push(lines.length && part.startsWith("|") ? part.slice(1) : line);
    }
    return {
      source: lines.join("\n").replaceAll('""', '"'),
      indent: raw.match(/\n([ \t]*)\|/)?.[1] || "",
      comments,
    };
  }

  // Locate the enclosing BSL token. A doubled quote is part of the string.
  function capture(model, selection) {
    const source = model.getValue();
    const a = model.getOffsetAt(selection.getStartPosition()),
      b = model.getOffsetAt(selection.getEndPosition());
    let start = -1;
    for (let i = 0; i < source.length && (i <= a || start >= 0); i++) {
      if (source.startsWith("//", i) &&
          (start < 0 || !source.slice(source.lastIndexOf("\n", i) + 1, i).trim())) {
        i = source.indexOf("\n", i);
        if (i < 0) break;
      } else if (source[i] === '"') {
        if (start < 0) start = i;
        else if (source[i + 1] === '"') i++;
        else {
          if (start <= a && b <= i + 1) {
            return {
              ...decode(source.slice(start + 1, i)),
              mode: "literal",
              range: monaco.Range.fromPositions(
                model.getPositionAt(start),
                model.getPositionAt(i + 1),
              ),
            };
          }
          start = -1;
        }
      }
    }
    if (a !== b) return { source: source.slice(a, b), mode: "selection", range: selection };
    const line = model
      .getLineContent(selection.startLineNumber)
      .slice(0, selection.startColumn - 1);
    return {
      source: "",
      mode: /=\s*$/u.test(line) ? "assignment" : "new",
      indent: line.match(/^\s*/)[0],
      range: selection,
    };
  }

  function quote(target, text) {
    const { indent = "", comments = [] } = target;
    const lines = text.replaceAll('"', '""').split(/\r?\n/);
    if (lines.length === 1 && comments.length)
      return "\n" + comments.map(c => c.line).join("\n") + "\n" + indent + '"' + lines[0] + '"';
    const result = lines.map((line, i) => (i ? indent + "|" : '"') + line);
    for (let i = comments.length - 1; i >= 0; i--) {
      const at = Math.min(comments[i].before, lines.length - 1);
      result[at] = comments[i].line + "\n" + result[at];
    }
    return result.join("\n") + '"';
  }
  return { capture, quote };
})();
