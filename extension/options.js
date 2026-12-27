// Firefox's `chrome` namespace is callback-only: use `browser` when present.
const api = globalThis.browser || chrome;
const DEFAULT_ENGINE_URL = "http://127.0.0.1:8787";
const $ = (id) => document.getElementById(id);
applyI18n();

// the version chip reads the manifest — a bump can never leave it stale
const MANIFEST = (api.runtime && api.runtime.getManifest)
  ? api.runtime.getManifest() : null;
if (MANIFEST && $("ver")) $("ver").textContent = "v" + MANIFEST.version;

// Normalize blank URLs back to the loopback default; reject non-http(s) URLs.
function normalizeEngineUrl(raw) {
  const trimmed = String(raw || "").trim().replace(/\/+$/, "");
  if (!trimmed) return { ok: true, url: DEFAULT_ENGINE_URL };
  try {
    const u = new URL(trimmed);
    if (u.protocol !== "http:" && u.protocol !== "https:") return { ok: false, url: trimmed };
    return { ok: true, url: u.origin + u.pathname.replace(/\/+$/, "") };
  } catch (_) {
    return { ok: false, url: trimmed };
  }
}

// The token is not a preference: without it the engine answers 401 to every
// request. The field is marked required, and an empty one keeps a warning on
// screen instead of waiting for a failed download to explain it (unreleased).
const tokenWarning = () => {
  const field = $("engineToken"), warn = $("tokenWarn");
  if (field && warn) warn.hidden = !!field.value.trim();
};

if ($("engineToken")) $("engineToken").addEventListener("input", tokenWarning);

// the token is a secret on a shared screen: hidden until asked (v0.5.19)
const reveal = $("reveal");
function syncRevealLabel() {
  if (!reveal) return;
  const field = $("engineToken");
  const shown = !!(field && field.type === "text");
  reveal.textContent = shown ? t("Hide") : t("Show");
  if (reveal.setAttribute) {
    reveal.setAttribute("aria-label", shown ? t("Hide the token") : t("Show the token"));
    reveal.setAttribute("aria-pressed", String(shown));
  }
}
if (reveal) {
  syncRevealLabel();
  reveal.onclick = () => {
    const field = $("engineToken");
    const hidden = field.type === "password";
    field.type = hidden ? "text" : "password";
    syncRevealLabel();
  };
}

let lastMsgRender = null;
function repaintLanguage() {
  applyI18n();
  syncRevealLabel();
  if (lastMsgRender && $("msg") && $("msg").textContent) {
    $("msg").textContent = lastMsgRender();
  }
}

async function resolveAppLang() {
  try {
    if (api.runtime && typeof api.runtime.sendMessage === "function") {
      const res = await api.runtime.sendMessage({ type: "appLanguage", timeoutMs: 800 });
      if (res && (res.lang === "en" || res.lang === "id")) return res.lang;
    }
  } catch (_) { /* fall back to browser language */ }
  return "";
}

async function applyStoredLang(pref) {
  const norm = normalizeExtLang(pref);
  if (norm === "en" || norm === "id") {
    if (setLang(norm)) repaintLanguage();
    return;
  }
  const appLang = await resolveAppLang();
  const next = (appLang === "en" || appLang === "id") ? appLang : browserLang();
  if (setLang(next)) repaintLanguage();
}

const extLangSel = $("extLang");
if (extLangSel) {
  extLangSel.onchange = async () => {
    const pref = normalizeExtLang(extLangSel.value);
    try {
      await api.storage.local.set({ extLang: pref });
    } catch (_) { /* ignore storage failure */ }
    await applyStoredLang(pref);
  };
}

const form = $("engineForm");
if (form) {
  form.onsubmit = (e) => {
    e.preventDefault();      // Enter must save, not reload the page
    $("save").click();
  };
}

let msgTimer = 0;
function showMsg(text, kind = "ok", ms = 5000, renderFn = null) {
  const el = $("msg");
  if (!el) return;
  lastMsgRender = renderFn;
  el.textContent = text;
  el.className = "msg" + (kind === "ok" ? "" : " " + kind);
  clearTimeout(msgTimer);
  if (ms > 0) {
    msgTimer = setTimeout(() => {
      el.textContent = "";
      lastMsgRender = null;
    }, ms);
  }
}

async function testConnection(url, token) {
  const ctrl = typeof AbortController === "function" ? new AbortController() : null;
  const timer = ctrl ? setTimeout(() => ctrl.abort(), 3000) : 0;
  try {
    const res = await fetch(url + "/version", {
      method: "GET",
      headers: { Authorization: "Bearer " + token },
      signal: ctrl ? ctrl.signal : undefined,
    });
    if (res.status === 401) {
      const renderFn = () => t("Token didn't match — copy it again from suravidl (401)");
      return { ok: false, kind: "bad", renderFn, text: renderFn() };
    }
    if (!res.ok) {
      const statusCode = res.status;
      const renderFn = () => t("Saved — unexpected response ({status})", { status: statusCode });
      return { ok: false, kind: "warn", renderFn, text: renderFn() };
    }
    let ver = "";
    try {
      const data = await res.json();
      ver = (data && (data.engine || data.version)) || "";
    } catch (_) {
      ver = "";
    }
    const renderFn = ver
      ? () => t("Connected to suravidl v{v}", { v: ver })
      : () => t("Connected to suravidl");
    return {
      ok: true,
      kind: "ok",
      renderFn,
      text: renderFn(),
    };
  } catch (_) {
    const renderFn = () => t("Saved — suravidl isn't running right now");
    return { ok: false, kind: "warn", renderFn, text: renderFn() };
  } finally {
    clearTimeout(timer);
  }
}

let userActed = false;

async function loadOptions() {
  let v = { engineUrl: DEFAULT_ENGINE_URL, engineToken: "", extLang: "auto" };
  try {
    const got = await api.storage.local.get({
      engineUrl: DEFAULT_ENGINE_URL,
      engineToken: "",
      extLang: "auto",
    });
    if (got) v = got;
  } catch (_) { /* keep defaults */ }
  const norm = normalizeEngineUrl(v.engineUrl);
  const url = norm.ok ? norm.url : DEFAULT_ENGINE_URL;
  const token = String(v.engineToken || "").trim();
  const pref = normalizeExtLang(v.extLang);
  if ($("engineUrl")) $("engineUrl").value = url;
  if ($("engineToken")) $("engineToken").value = token;
  if (extLangSel) extLangSel.value = pref;
  if (pref === "en" || pref === "id") {
    if (setLang(pref)) repaintLanguage();
  }
  tokenWarning();
  // Quietly verify connection on open when a token is already saved.
  if (token && !userActed) {
    const res = await testConnection(url, token);
    if (!userActed && $("msg") && !$("msg").textContent) {
      showMsg(res.text, res.kind, 0, res.renderFn);
    }
    if (pref === "auto" && !userActed) {
      applyStoredLang("auto").catch(() => {});
    }
  } else if (pref === "auto" && !userActed) {
    applyStoredLang("auto").catch(() => {});
  }
}
loadOptions();

$("save").onclick = async () => {
  userActed = true;
  const norm = normalizeEngineUrl($("engineUrl").value);
  if (!norm.ok) {
    const renderFn = () => t("Enter a valid http:// or https:// URL");
    showMsg(renderFn(), "bad", 6000, renderFn);
    return;
  }
  const url = norm.url;
  const token = $("engineToken").value.trim();
  $("engineUrl").value = url;
  await api.storage.local.set({
    engineUrl: url,
    engineToken: token,
    discoveredUrl: "",
  });
  tokenWarning();
  if (!token) {
    const renderFn = () => t("saved — but no token: downloads will be refused");
    showMsg(renderFn(), "warn", 5000, renderFn);
    return;
  }
  const waitFn = () => t("Testing connection…");
  showMsg(waitFn(), "warn", 0, waitFn);
  const res = await testConnection(url, token);
  showMsg(res.text, res.kind, 6000, res.renderFn);
};
