/* Colour mode: "color" (default, the anime palette) or "dark".
   Loaded in <head> without defer so the saved mode is set before first paint. */
(function () {
  const KEY = "avg-mode";
  const root = document.documentElement;
  let mode = "color";
  try { if (localStorage.getItem(KEY) === "dark") mode = "dark"; } catch (e) {}
  root.dataset.mode = mode;

  function label() {
    const key = mode === "dark" ? "themeToLight" : "themeToDark";
    const fallback = mode === "dark" ? "Switch to colour mode" : "Switch to dark mode";
    const text = typeof I18N !== "undefined" ? I18N.t(key) : fallback;
    return text === key ? fallback : text;
  }

  function sync() {
    document.querySelectorAll("[data-theme-toggle]").forEach((btn) => {
      btn.setAttribute("aria-pressed", String(mode === "dark"));
      btn.setAttribute("aria-label", label());
      btn.title = label();
    });
  }

  function set(next) {
    mode = next;
    root.dataset.mode = mode;
    try { localStorage.setItem(KEY, mode); } catch (e) {}
    sync();
  }

  document.addEventListener("DOMContentLoaded", () => {
    document.querySelectorAll("[data-theme-toggle]").forEach((btn) =>
      btn.addEventListener("click", () => set(mode === "dark" ? "color" : "dark")));
    sync();
    if (typeof I18N !== "undefined") I18N.onChange(sync);

    // Navbar account menu (<details>): close on outside click and on Escape
    document.addEventListener("click", (e) => {
      document.querySelectorAll(".account-menu[open]").forEach((m) => { if (!m.contains(e.target)) m.open = false; });
    });
    document.addEventListener("keydown", (e) => {
      if (e.key !== "Escape") return;
      document.querySelectorAll(".account-menu[open]").forEach((m) => { m.open = false; m.querySelector("summary").focus(); });
    });
  });
})();
