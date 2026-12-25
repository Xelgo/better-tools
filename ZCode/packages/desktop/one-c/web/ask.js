// Questions of the IDE in its own window: the one of the browser has English buttons and no title.
// Unlike confirm() the page goes on while it is open: a caller checks its state again after the answer.
window.ask = (() => {
  let last = Promise.resolve();
  // With a choice the answer "yes" is the number of the chosen option as text, the first one is the default.
  function show(text, { title, yes, no = "Отмена", danger = false, choice }) {
    return new Promise((resolve) => {
      const focused = document.activeElement;
      const box = document.createElement("dialog");
      box.className = "question";
      box.innerHTML = '<div class="wsBar"><strong id="questionTitle"></strong></div><p id="questionText"></p>' +
        '<div class="wsFoot"><button type="button" class="yes"></button><button type="button"></button></div>';
      box.setAttribute("aria-labelledby", "questionTitle");
      box.setAttribute("aria-describedby", "questionText");
      const [heading, message, accept, refuse] = box.querySelectorAll("strong, p, button");
      heading.textContent = title;
      message.textContent = text;
      accept.textContent = yes;
      accept.classList.toggle("danger", danger);
      refuse.textContent = no;
      refuse.hidden = !no;
      const select = choice && document.createElement("select");
      if (select) {
        const label = document.createElement("label");
        label.append(choice.label, select);
        choice.options.forEach((option, i) => select.add(new Option(option, String(i))));
        message.after(label);
      }
      accept.onclick = () => box.close("yes");
      refuse.onclick = () => box.close();
      box.onkeydown = (e) => {
        // The keys of a question do not reach the page under it, as with confirm().
        e.stopPropagation();
        // A held key must not answer. Escape left to the browser may close the window below as well.
        if (e.key === "Escape" || (e.key === "Enter" && e.repeat)) e.preventDefault();
        if (e.key === "Escape") box.close();
      };
      box.onclose = () => {
        box.remove();
        if (focused?.isConnected) focused.focus();
        resolve(box.returnValue === "yes" && (select ? select.value : true));
      };
      document.body.append(box);
      box.showModal();
      // Enter does not destroy anything by itself.
      (danger && no ? refuse : accept).focus();
    });
  }
  // The next question waits for the answer to the previous one.
  return (text, options) => (last = last.then(() => show(text, options)));
})();
// 1C that only reads finishes by itself after a stop. Only the user may end it by force.
window.askForcedEnd = () => ask(
  "Завершайте 1С принудительно, только если она зависла. Она читает базу, но обрыв может повредить " +
    "локальный кеш базы на этом компьютере. Тогда 1С покажет \"Ошибка формата потока\", и кеш придётся очистить.",
  { title: "Завершить 1С принудительно?", yes: "Завершить", no: "Подождать", danger: true },
);
