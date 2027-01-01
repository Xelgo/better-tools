window.createQueryControls = (ctx) => {
  const { changePage, preview } = ctx;

  const el = (tag, cls = "", text = "") => {
    const node = document.createElement(tag);
    node.className = cls;
    node.textContent = text;
    return node;
  };
  const empty = (msg) => el("div", "qempty", msg);
  function button(text, action, glyph = "", title = "") {
    const b = el("button", "", text);
    if (glyph) b.insertAdjacentHTML("afterbegin", icon(glyph));
    b.title = title || text;
    b.onclick = action;
    return b;
  }
  function input(value, title, fn, cls = "") {
    const node = el("input", cls);
    node.placeholder = node.title = title;
    node.setAttribute("aria-label", title);
    node.value = value;
    node.oninput = () => {
      fn(node.value);
      preview();
    };
    return node;
  }
  function select(list, value, title, fn, caption = item => item) {
    const node = el("select");
    node.setAttribute("aria-label", title);
    for (const item of list) node.add(new Option(caption(item), item));
    node.value = value;
    node.onchange = () => {
      fn(node.value);
      preview();
    };
    return node;
  }
  function moveButtons(list, item, remove, paint, commit = true) {
    const box = el("div", "buttons");
    for (const dir of [-1, 1]) {
      const b = button(
        "",
        () => {
          const i = list.indexOf(item);
          list.splice(i, 1);
          list.splice(i + dir, 0, item);
          paint();
          if (commit) preview();
        },
        dir < 0 ? "arrow-up" : "arrow-down",
        dir < 0 ? tr("Выше") : tr("Ниже"),
      );
      b.disabled = !list[list.indexOf(item) + dir];
      box.append(b);
    }
    box.append(
      button(
        "",
        () => {
          remove();
          paint();
          if (commit) preview();
        },
        "x",
        tr("Убрать"),
      ),
    );
    return box;
  }
  let dragged;
  function drag(node, kind, item) {
    node.draggable = true;
    node.ondragstart = (e) => {
      dragged = { kind, item };
      e.dataTransfer.setData("application/x-onec-query", kind);
      e.dataTransfer.effectAllowed = "copy";
    };
    node.ondragend = () => {
      dragged = null;
    };
  }
  function drop(node, kind, accept) {
    node.ondragover = (e) => {
      if (dragged?.kind !== kind) return;
      e.preventDefault();
      e.dataTransfer.dropEffect = "copy";
      node.classList.add("drop-target");
    };
    node.ondragleave = () => node.classList.remove("drop-target");
    node.ondrop = (e) => {
      if (dragged?.kind !== kind) return;
      e.preventDefault();
      node.classList.remove("drop-target");
      accept(dragged.item);
      dragged = null;
    };
  }
  const bar = (...items) => {
    const b = el("div", "qbar");
    b.append(...items);
    return b;
  };
  function check(text, value, update) {
    const l = el("label"),
      box = el("input");
    box.type = "checkbox";
    box.checked = !!value;
    box.onchange = () => {
      update(box.checked);
      preview();
    };
    l.append(box, text);
    return l;
  }
  function actions(host, add, all, remove, clear) {
    host.replaceChildren();
    [add, all, remove, clear].forEach((fn, i) => {
      const b = button(
        ["›", "»", "‹", "«"][i],
        fn,
        "",
        [tr("Добавить"), tr("Добавить все"), tr("Убрать"), tr("Убрать все")][i],
      );
      b.disabled = !fn;
      host.append(b);
    });
  }
  function transfer(host, items, selected, label, repaint, caption, render = label) {
    const box = el("div", "dual");
    const left = el("div", "qlist"),
      right = el("div", "qlist"),
      arrows = el("div", "qtransfer");
    let a, b;
    const available = items.filter((x) => !selected.includes(x));
    const update = () => {
      repaint();
      preview();
    };
    const add = (x) => {
      if (x != null && !selected.includes(x)) {
        selected.push(x);
        update();
      }
    };
    const remove = (x) => {
      if (x != null) {
        selected.splice(selected.indexOf(x), 1);
        update();
      }
    };
    const mark = (node) => {
      node.parentElement.querySelector(".chosen")?.classList.remove("chosen");
      node.classList.add("chosen");
    };
    for (const item of available) {
      const n = button(label(item), () => {
        a = item;
        mark(n);
      });
      n.ondblclick = () => add(item);
      left.append(n);
    }
    for (const item of selected) {
      const row = el("div", "qline"),
        value = render(item);
      row.append(
        typeof value === "string" ? el("span", "", value) : value,
        moveButtons(selected, item, () => selected.splice(selected.indexOf(item), 1), repaint),
      );
      row.onclick = () => {
        b = item;
        mark(row);
      };
      row.ondblclick = (e) => {
        if (e.target.tagName === "SPAN") remove(item);
      };
      right.append(row);
    }
    actions(
      arrows,
      () => add(a ?? available[0]),
      () => {
        selected.push(...available);
        update();
      },
      () => remove(b ?? selected[0]),
      () => {
        selected.length = 0;
        update();
      },
    );
    const column = (name, body) => {
      const col = el("div", "qcol");
      col.append(bar(el("b", "", name)), body);
      return col;
    };
    box.append(column(tr("Доступные поля"), left), arrows, column(caption, right));
    host.append(box);
  }
  function edit(title, values, apply, fields = [], scope = {}) {
    const d = $("querySub");
    d.replaceChildren(bar(el("strong", "", title)));
    const controls = Object.entries(values).map(([label, value]) => {
      const n = el("textarea");
      n.rows = [tr.mark("Псевдоним"), tr.mark("Источник"), tr.mark("Таблица")].includes(label) ? 1 : 5;
      n.value = value;
      n.setAttribute("aria-label", tr(label));
      if (label === tr.mark("Выражение") || label === tr.mark("Параметры") || label === tr.mark("Текст запроса")) {
        ui.hints.bind(n, label === "Текст запроса" ? "text" : "field", scope);
        d.firstChild.append(el("div", "fill"), ui.hints.trigger(n));
      }
      d.append(el("b", "", tr(label)), n);
      return n;
    });
    if (fields.length) {
      const picker = select(
        [tr("Вставить поле"), ...fields],
        tr("Вставить поле"),
        tr("Поле выражения"),
        (v) => {
          const area =
            controls[Object.keys(values).indexOf("Параметры")] || controls[0];
          area.setRangeText(v, area.selectionStart, area.selectionEnd, "end");
          area.focus();
          picker.selectedIndex = 0;
        },
      );
      d.append(picker);
    }
    const warning = el("span");
    const ok = () => {
      const error = apply(...controls.map((n) => n.value.trim()));
      if (error) {
        warning.textContent = error;
        return;
      }
      d.close();
      changePage(ctx.page);
      preview();
    };
    d.append(
      bar(
        warning,
        el("div", "fill"),
        button(tr("ОК"), ok),
        button(tr("Отмена"), () => d.close()),
      ),
    );
    d.onkeydown = (e) => {
      e.stopPropagation();
      if (e.key === "Enter" && e.ctrlKey) ok();
    };
    d.showModal();
    controls[0].focus();
  }

  // Keep complex expressions intact, including the AND inside BETWEEN.
  function predicates(host, source, names, update, scope = {}) {
    const terms = /МЕЖДУ|ВЫБОР/iu.test(source)
      ? null
      : window.queryModel.split(source, ["И", "ИЛИ"]);
    const rows = (terms || [["", source]])
      .filter(([, v]) => v)
      .map(([logic, text]) => ({ logic, text }));
    function commit() {
      update(rows.map((r, i) => (i ? r.logic + " " : "") + r.text).join("\n"));
      preview();
    }
    function render() {
      host.replaceChildren();
      rows.forEach((item, i) => {
        const row = el("div", "qline predicate");
        row.append(el("small", "", String(i + 1)));
        if (i)
          row.append(
            select(["И", "ИЛИ"], item.logic, tr("Связка"), (v) => {
              item.logic = v;
              commit();
            }),
          );
        const simple =
          /^([\p{L}_][\p{L}\d_.]*)\s*(<>|>=|<=|=|>|<|В ИЕРАРХИИ|ПОДОБНО|ССЫЛКА|В)(?:\s+|(?=\())(.+)$/iu;
        const match = simple.exec(item.text);
        const custom = item.custom ?? !match;
        const toggle = check("ƒ", custom, (v) => {
          if (!v && !simple.test(item.text)) {
            toggle.firstChild.checked = true;
            ctx.message(tr("Для обычного условия укажите поле, оператор и значение"));
            return;
          }
          item.custom = v;
          render();
        });
        toggle.firstChild.title = tr("Произвольное условие");
        row.append(toggle);
        if (custom || !match) {
          row.append(
            ui.hints.bind(
              input(item.text, tr("Условие"), (v) => {
                item.text = v;
                commit();
              }),
              "condition",
              scope,
            ),
          );
        } else {
          const change = () => {
            item.text = left.value + " " + op.value + " " + right.value;
            commit();
          };
          const left = select(
            [...new Set([match[1], ...names])],
            match[1],
            tr("Левое выражение"),
            change,
          );
          const op = select(
            ["=", "<>", ">", "<", ">=", "<=", "В", "В ИЕРАРХИИ", "ПОДОБНО", "ССЫЛКА"],
            match[2].toUpperCase(),
            tr("Сравнение"),
            change,
          );
          const right = ui.hints.bind(input(match[3], tr("Правое выражение"), change), "condition", {
            ...scope,
            operator: op,
          });
          row.append(left, op, right);
        }
        row.append(
          button(
            "",
            () => {
              rows.splice(i + 1, 0, { ...item, logic: "И" });
              commit();
              render();
            },
            "copy",
            tr("Копировать условие"),
          ),
          button(
            "",
            () => {
              rows.splice(i, 1);
              commit();
              render();
            },
            "x",
            tr("Удалить условие"),
          ),
        );
        host.append(row);
      });
    }
    render();
  }
  const ui = {
    predicates,
    el,
    empty,
    button,
    input,
    select,
    moveButtons,
    drag,
    drop,
    bar,
    check,
    actions,
    transfer,
    edit,
  };
  return ui;
};
