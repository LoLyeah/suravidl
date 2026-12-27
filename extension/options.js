const $ = (id) => document.getElementById(id);
applyI18n();

// the version chip reads the manifest — a bump can never leave it stale
const MANIFEST = (chrome.runtime && chrome.runtime.getManifest)
  ? chrome.runtime.getManifest() : null;
if (MANIFEST && $("ver")) $("ver").textContent = "v" + MANIFEST.version;

// The token is not a preference: without it the engine answers 401 to every
// request. The field is marked required, and an empty one keeps a warning on
// screen instead of waiting for a failed download to explain it (unreleased).
const tokenWarning = () => {
  const field = $("engineToken"), warn = $("tokenWarn");
  if (field && warn) warn.hidden = !!field.value.trim();
};

chrome.storage.local.get({ engineUrl: "http://127.0.0.1:8787", engineToken: "" }, (v) => {
  if ($("engineUrl")) $("engineUrl").value = v.engineUrl;
  if ($("engineToken")) $("engineToken").value = v.engineToken;
  tokenWarning();
});
if ($("engineToken")) $("engineToken").addEventListener("input", tokenWarning);

// the token is a secret on a shared screen: hidden until asked (v0.5.19)
const reveal = $("reveal");
if (reveal) {
  reveal.onclick = () => {
    const field = $("engineToken");
    const hidden = field.type === "password";
    field.type = hidden ? "text" : "password";
    reveal.textContent = t(hidden ? "Hide" : "Show");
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
      return { ok: false, kind: "bad", text: t("Token rejected (401)") };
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

$("save").onclick = async () => {
  const url = $("engineUrl").value.trim().replace(/\/$/, "");
  const token = $("engineToken").value.trim();
  await chrome.storage.local.set({
    engineUrl: url,
    engineToken: token,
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
