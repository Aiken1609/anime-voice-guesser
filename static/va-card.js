/* Voice actor profile card: hover (or keyboard focus) any element with
   data-va-card and a small card shows the photo, name, voice language and roles.

   Attributes on the trigger:
     data-va-name, data-va-jp, data-va-image, data-va-initials,
     data-va-lang   (MAL language name, "Japanese" = original),
     data-va-roles  (JSON: [["Character", "Anime"], ...])

   One card lives in <body> with position:fixed, so a carousel's overflow
   never clips it; delegation covers slides and answers drawn later by JS. */
(function () {
  const ORIGINAL = "Japanese";
  const MAX_ROLES = 3;
  const GAP = 12;
  let card = null;
  let current = null;

  const t = (key, fallback) => {
    const text = typeof I18N !== "undefined" ? I18N.t(key) : key;
    return text === key ? fallback : text;
  };
  const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

  function ensureCard() {
    if (card) return card;
    card = document.createElement("div");
    card.className = "va-card";
    card.id = "vaCard";
    card.setAttribute("role", "tooltip");
    card.hidden = true;
    document.body.appendChild(card);
    return card;
  }

  function render(el) {
    const d = el.dataset;
    let roles = [];
    try { roles = JSON.parse(d.vaRoles || "[]"); } catch (e) { roles = []; }
    const lang = d.vaLang || ORIGINAL;
    const langText = lang === ORIGINAL ? t("voiceOriginal", "Japanese (original)") : `${lang} ${t("voiceDub", "dub")}`;
    const photo = d.vaImage
      ? `<img class="va-card-photo" src="${esc(d.vaImage)}" alt="" referrerpolicy="no-referrer">`
      : `<span class="va-card-photo va-card-initials" aria-hidden="true">${esc(d.vaInitials || "")}</span>`;
    const list = roles.slice(0, MAX_ROLES).map(([c, a]) =>
      `<li>${esc(c)} <span>${esc(a)}</span></li>`).join("");
    ensureCard().innerHTML = `
      ${photo}
      <div class="va-card-body">
        <p class="va-card-name">${esc(d.vaName)}</p>
        ${d.vaJp ? `<p class="va-card-jp">${esc(d.vaJp)}</p>` : ""}
        <p class="va-card-label">${esc(t("vaCardVoice", "Voice"))}</p>
        <p><span class="va-card-chip${lang === ORIGINAL ? " is-original" : ""}">${esc(langText)}</span></p>
        ${list ? `<p class="va-card-label">${esc(t("vaCardRoles", "Roles"))}</p><ul class="va-card-roles">${list}</ul>` : ""}
      </div>`;
  }

  function place(el) {
    const r = el.getBoundingClientRect();
    const w = card.offsetWidth;
    const h = card.offsetHeight;
    const vw = document.documentElement.clientWidth;
    const vh = window.innerHeight;
    // Right of the photo if it fits, else left, else below
    let left = r.right + GAP;
    let top = r.top + r.height / 2 - h / 2;
    if (left + w > vw - GAP) left = r.left - GAP - w;
    if (left < GAP) {
      left = Math.min(Math.max(GAP, r.left), vw - GAP - w);
      top = r.bottom + GAP;
      if (top + h > vh - GAP) top = r.top - GAP - h;
    }
    top = Math.min(Math.max(GAP, top), vh - GAP - h);
    card.style.left = `${Math.round(left)}px`;
    card.style.top = `${Math.round(top)}px`;
  }

  let follow = 0;

  // The carousel can glide the photo away (auto-advance): follow it, close once it leaves
  function track() {
    if (!current) return;
    const r = current.getBoundingClientRect();
    const box = (current.closest(".hero-carousel") || document.documentElement).getBoundingClientRect();
    const visible = r.width > 0 && r.right > box.left + 4 && r.left < box.right - 4;
    if (!visible || !current.isConnected) { hide(); return; }
    place(current);
  }

  function show(el) {
    if (current === el) return;
    current = el;
    render(el);
    card.hidden = false;
    place(el);
    el.setAttribute("aria-describedby", "vaCard");
    requestAnimationFrame(() => card.classList.add("is-open"));
    clearInterval(follow);
    follow = setInterval(track, 200);
  }

  function hide() {
    if (!current) return;
    clearInterval(follow);
    current.removeAttribute("aria-describedby");
    current = null;
    if (card) { card.classList.remove("is-open"); card.hidden = true; }
  }

  const trigger = (node) => node && node.closest && node.closest("[data-va-card]");

  document.addEventListener("mouseover", (e) => { const el = trigger(e.target); if (el) show(el); });
  document.addEventListener("mouseout", (e) => {
    if (current && trigger(e.target) === current && !current.contains(e.relatedTarget)) hide();
  });
  document.addEventListener("focusin", (e) => { const el = trigger(e.target); if (el) show(el); else hide(); });
  document.addEventListener("focusout", (e) => { if (trigger(e.target) === current) hide(); });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") hide(); });
  // The photo moved under the card (scroll, carousel glide): close rather than float off
  window.addEventListener("scroll", hide, true);
  window.addEventListener("resize", hide);
  document.addEventListener("pointerdown", (e) => { if (!trigger(e.target)) hide(); });
})();
