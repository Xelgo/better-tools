window.bslLiteral = (() => {
  // Locate the enclosing BSL token. A doubled quote is part of the string.
  function capture(model, selection) {
    const source = model.getValue();
    const a = model.getOffsetAt(selection.getStartPosition()),
      b = model.getOffsetAt(selection.getEndPosition());
    let start = -1;
    for (let i = 0; i < source.length && (i <= a || start >= 0); i++) {
      if (start < 0 && source.startsWith("//", i)) {
        i = source.indexOf("\n", i);
        if (i < 0) break;
      } else if (source[i] === '"') {
        if (start < 0) start = i;
        else if (source[i + 1] === '"') i++;
        else {
          if (start <= a && b <= i + 1) {
            const value = source
              .slice(start + 1, i)
              .replaceAll('""', '"')
              .replace(/\r?\n[ \t]*\|/g, "\n");
            const indent = source.slice(start + 1, i).match(/\r?\n([ \t]*)\|/)?.[1] || "";
            return {
              source: value,
              mode: "literal",
              indent,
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
    return (
      '"' + text.replaceAll('"', '""').replace(/\r?\n/g, "\n" + (target.indent || "") + "|") + '"'
    );
  }
  return { capture, quote };
})();
