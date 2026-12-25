// Runs before the content of the page: the first paint already has the chosen colors.
window.ideTheme = (() => {
  const system = matchMedia("(prefers-color-scheme: dark)");
  const names = { system: "Авто", light: "Светлая", dark: "Тёмная" };
  // The sprite has no letter in a circle. The size and the line come from the common style of icons.
  const auto = '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="10"/>' +
    '<path d="m8 16.5 4-9.5 4 9.5M9.3 13.5h5.4"/></svg>';
  let mode = document.documentElement.dataset.theme || "system";

  function paint() {
    const dark = mode === "system" ? system.matches : mode === "dark";
    document.body.classList.toggle("dark", dark);
    window.monaco?.editor?.setTheme(dark ? "zc-dark" : "zc-light");
  }

  function showMode() {
    const button = document.getElementById("theme");
    button.innerHTML = mode === "system" ? auto : icon(mode === "dark" ? "moon" : "sun");
    button.title = "Тема: " + names[mode];
    button.setAttribute("aria-label", button.title);
  }

  system.addEventListener("change", paint);
  paint();
  return {
    showMode,
    set(value = "system") {
      mode = value;
      paint();
      showMode();
      window.oneCTheme?.(mode);
    },
    /** The mode after "Авто" is the opposite of the system, so the first click always changes the look. */
    next() {
      const [other, same] = system.matches ? ["light", "dark"] : ["dark", "light"];
      return { system: other, [other]: same, [same]: "system" }[mode];
    },
  };
})();
