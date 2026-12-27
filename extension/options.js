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
if (reveal) {
  if (reveal.setAttribute) {
    reveal.setAttribute("aria-label", t("Show the token"));
    reveal.setAttribute("aria-pressed", "false");
  }
  reveal.onclick = () => {
    const field = $("engineToken");
    const hidden = field.type === "password";
    field.type = hidden ? "text" : "password";
    reveal.textContent = t(hidden ? "Hide" : "Show");
    if (reveal.setAttribute) {
      reveal.setAttribute("aria-label", t(hidden ? "Hide the token" : "Show the token"));
      reveal.setAttribute("aria-pressed", String(hidden));
    }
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
function showMsg(text, kind = "ok", ms = 5000) {
  const el = $("msg");
  if (!el) return;
  el.textContent = text;
  el.className = "msg" + (kind === "ok" ? "" : " " + kind);
  clearTimeout(msgTimer);
  if (ms > 0) msgTimer = setTimeout(() => { el.textContent = ""; }, ms);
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
      return { ok: false, kind: "bad", text: t("Token didn't match — copy it again from suravidl (401)") };
    }
    if (!res.ok) {
      return { ok: false, kind: "warn", text: t("Saved — unexpected response ({status})", { status: res.status }) };
    }
    let ver = "";
    try {
      const data = await res.json();
      ver = (data && (data.engine || data.version)) || "";
    } catch (_) {
      ver = "";
    }
    return {
      ok: true,
      kind: "ok",
      text: ver ? t("Connected to suravidl v{v}", { v: ver }) : t("Connected to suravidl"),
    };
  } catch (_) {
    return { ok: false, kind: "warn", text: t("Saved — suravidl isn't running right now") };
  } finally {
    clearTimeout(timer);
  }
}

let userActed = false;

async function loadOptions() {
  let v = { engineUrl: DEFAULT_ENGINE_URL, engineToken: "" };
  try {
    const got = await api.storage.local.get({ engineUrl: DEFAULT_ENGINE_URL, engineToken: "" });
    if (got) v = got;
  } catch (_) { /* keep defaults */ }
  const norm = normalizeEngineUrl(v.engineUrl);
  const url = norm.ok ? norm.url : DEFAULT_ENGINE_URL;
  const token = String(v.engineToken || "").trim();
  if ($("engineUrl")) $("engineUrl").value = url;
  if ($("engineToken")) $("engineToken").value = token;
  tokenWarning();
  // Quietly verify connection on open when a token is already saved.
  if (token && !userActed) {
    const res = await testConnection(url, token);
    if (!userActed && $("msg") && !$("msg").textContent) {
      showMsg(res.text, res.kind, 0);
    }
  }
}
loadOptions();

$("save").onclick = async () => {
  userActed = true;
  const norm = normalizeEngineUrl($("engineUrl").value);
  if (!norm.ok) {
    showMsg(t("Enter a valid http:// or https:// URL"), "bad", 6000);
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
    showMsg(t("saved — but no token: downloads will be refused"), "warn", 5000);
    return;
  }
  showMsg(t("Testing connection…"), "warn", 0);
  const res = await testConnection(url, token);
  showMsg(res.text, res.kind, 6000);
};
