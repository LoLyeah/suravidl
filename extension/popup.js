// The popup is a doorman, not a download manager (v0.39.0).
//
// It shows what the page is playing, in plain words, and offers two doors:
// the quality route hands the find to the suravidl app (where the real
// formats are, and where the user picks); the quick route queues the best
// quality straight away for people who just want the file. No raw URLs, no
// per-stream rows: the engine does the work, with the captured request
// headers, from either door.
//
// v0.40.7: the chooser is a checkbox list — tick several and the quick door
// queues them all in one batch call; the quality door keeps its one pick
// (the first ticked) because the app's chooser is for one stream.
//
// Firefox's `chrome` namespace is callback-only (measured on Firefox 157):
// every `await` here needs the promise namespace, which Firefox calls
// `browser`; Chrome has no `browser` and its `chrome.*` returns promises.
const api = globalThis.browser || chrome;
const $ = (id) => document.getElementById(id);

// the version chip reads the manifest — a bump can never leave it stale
const MANIFEST = (api.runtime && api.runtime.getManifest)
  ? api.runtime.getManifest() : null;
if (MANIFEST && $("ver")) $("ver").textContent = "v" + MANIFEST.version;
applyI18n();   // the static strings; dynamic ones go through t() at paint

let TAB = null;
let ITEMS = [];      // every find on the tab
let RANK = null;     // the engine's shape for them (hides fragments)
let SHAPE = null;    // the manifests' own shape: variants + audio tracks
let SENT = false;
let INPUTS = [];     // the live row checkboxes, in list order
let SHOW_PARTS = false;  // a stream's variants/audio unfold on demand
let SHOW_OLDER = false;  // the finds from before the newest video, on demand
let POSTER = "";    // the player's own poster image for this page, when it has one
let MSE = false;    // the player is fed by JavaScript: no file is on the wire
let USER_TOUCHED_TICKS = false;
let LAST_ENGINE_STATE = null;
let LAST_RECENT = null;
let OLDEXT_MODE = "";   // "app" | "ext" | ""
const OPEN_RAW_URLS = new Set();

const _urlCache = new Map();
function parseUrl(url) {
  let u = _urlCache.get(url);
  if (u !== undefined) return u;
  try { u = new URL(url); } catch (_) { u = null; }
  if (_urlCache.size > 500) _urlCache.clear();
  _urlCache.set(url, u);
  return u;
}

let _rankFor = null;
let _rankMap = Object.create(null);
function rankMap() {
  if (_rankFor !== RANK) {
    _rankFor = RANK;
    _rankMap = Object.create(null);
    for (const it of (RANK && RANK.items) || []) _rankMap[it.url] = it;
  }
  return _rankMap;
}

let _shapeFor = null;
let _shapeChildren = new Map();
let _shapeMasters = new Map();
function ensureShapeIndex() {
  if (_shapeFor === SHAPE) return;
  _shapeFor = SHAPE;
  _shapeChildren = new Map();
  _shapeMasters = new Map();
  for (const it of (SHAPE && SHAPE.items) || []) {
    if (it.master) _shapeMasters.set(it.url, it);
    for (const v of it.variants || []) {
      if (!_shapeChildren.has(v.url)) {
        _shapeChildren.set(v.url, { role: "variant", res: resFromResolution(v.res), name: "" });
      }
    }
    for (const a of it.audio || []) {
      if (!_shapeChildren.has(a.url)) {
        _shapeChildren.set(a.url, { role: "audio", res: "", name: a.name || a.lang || "" });
      }
    }
  }
}

// Visible finds, playlists first: a manifest is the thing worth choosing —
// its fragments are pieces of it. No rank answer (engine down) shows
// everything; a shell never hides something on a guess. Newest first, within
// each class: on a feed the most recent find is the video on screen, and the
// list used to put the oldest one at the top — under the default tick
// (v0.5.20).
function visibleItems() {
  const shape = rankMap();
  const visible = ITEMS.filter((m) => !(shape[m.url] && shape[m.url].hidden));
  const ordered = visible.length ? visible : ITEMS.slice();
  // The URL's own shape is the floor: an .m3u8/.mpd master is a manifest
  // whatever the engine says, even when it is down. The engine still decides
  // what to hide.
  const newest = (a, b) => (b.foundAt || 0) - (a.foundAt || 0);
  const manifests = [];
  const rest = [];
  const playlists = [];
  for (const m of ordered) {
    const kind = roleOf(m.url).role === "master"
      ? "manifest"
      : ((shape[m.url] && shape[m.url].kind) || "");
    if (kind === "manifest") manifests.push(m);
    else rest.push(m);
    if (/\.(m3u8|mpd)(\?|$)/i.test(m.url)) playlists.push(m);
  }
  manifests.sort(newest);
  rest.sort(newest);
  // Next to a playlist, a fragment is a piece of it: X's player fetches an
  // fMP4 init file and .m4s slices on the same host as the variant playlist,
  // and the list offered them as downloads — a card that fetched 700 KB of
  // header and called it a video (v0.5.27). The engine's rank hides the
  // .m4s ones; the init is a plain .mp4, so it is caught here by name.
  if (playlists.length) {
    const hosts = new Set(playlists.map((m) => hostOf(m.url)));
    return manifests.concat(rest.filter((m) =>
      !hosts.has(hostOf(m.url)) || !isFragment(m)));
  }
  return manifests.concat(rest);
}

// A slice of a stream that happens to be served as its own file: an HLS
// segment by extension, or an fMP4 init named by a bare hash (X).
const SEG_EXT = /\.(ts|m4s|m4f|cmfv|cmfa)(\?|$)/i;
const INIT_PATH = /\/vid\/[^?]*\/[A-Za-z0-9_-]{10,24}\.mp4(\?|$)/i;

function isFragment(m) {
  if (SEG_EXT.test(m.url)) return true;
  return INIT_PATH.test(m.url);
}

// Same video, or the one before it? A player asks for its rendition and its
// audio within a second of each other on one origin; a feed's next video
// arrives when the previous one ends. Finds quieter than this belong to
// another video, and fold away (v0.5.20).
const CLUSTER_GAP = 4000;

function hostOf(url) {
  const u = parseUrl(url);
  return u ? u.origin : "";
}

// The CDN shards per object, so a reel's picture and its soundtrack can sit
// on different edge hosts (video-iad3-1 vs video-iad3-2). Grouping by exact
// origin split those pairs and the download lost its sound; the asset id in
// `efg` is the true key, the registrable domain the fallback (v0.5.28).
function siteOf(url) {
  const u = parseUrl(url);
  return u ? u.hostname.split(".").slice(-2).join(".") : "";
}

function clusterKey(m) {
  return m.asset ? "asset:" + m.asset : "site:" + siteOf(m.url);
}

// Some videos are only reachable through the page itself: a friends-only
// reel, an unlisted post. Sniffed CDN URLs are signed for the player that
// fetched them, and Meta's CDN refuses a replay of a range-locked address.
// The app's own yt-dlp path takes the page URL and its saved cookies, so the
// extension offers that door on the sites it knows (v0.5.30).
const PAGE_HOSTS = /^(?:www\.|m\.|mobile\.)?(facebook\.com|fb\.watch|x\.com|twitter\.com|instagram\.com|tiktok\.com|youtube\.com|youtu\.be|vimeo\.com)$/i;
const PAGE_PATH = /(?:^|\/)(reel|reels|videos?|watch|status|stories|posts?|p|tv)(?:\/|$)|\/status\/\d+/i;
const MATCH_TIMEOUT_MS = 1500;
const PAGE_LINKS_MAX = 40;
const MATCH_BATCH_MAX = 25;
const MATCH_URL_MAX = 2048;
let ENGINE_BASE = "";
const _doorCache = new Map();

// "0.5.9" < "0.5.24", which string comparison gets wrong.
function versionLess(a, b) {
  const num = (v) => String(v || "").split(".").map((x) => parseInt(x, 10) || 0);
  const [x, y] = [num(a), num(b)];
  for (let i = 0; i < 3; i += 1) {
    if ((x[i] || 0) !== (y[i] || 0)) return (x[i] || 0) < (y[i] || 0);
  }
  return false;
}

async function engineBase() {
  if (ENGINE_BASE) return ENGINE_BASE;
  try {
    const stored = await api.storage.local.get({ discoveredUrl: "", engineUrl: "" });
    return String(stored.discoveredUrl || stored.engineUrl || "").replace(/\/$/, "");
  } catch (_) {
    return "";
  }
}

async function matchUrls(urls, timeoutMs = MATCH_TIMEOUT_MS) {
  if (!Array.isArray(urls) || !urls.length) return [];
  if (typeof fetch !== "function") return null;
  const base = await engineBase();
  if (!base) return null;
  const ctrl = typeof AbortController === "function" ? new AbortController() : null;
  const timer = ctrl ? setTimeout(() => ctrl.abort(), timeoutMs) : null;
  try {
    const res = await fetch(base + "/match", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ urls }),
      cache: "no-store",
      signal: ctrl ? ctrl.signal : undefined,
    });
    if (!res || !res.ok) return null;
    const body = await res.json();
    return Array.isArray(body && body.matches) ? body.matches : null;
  } catch (_) {
    return null;
  } finally {
    if (timer) clearTimeout(timer);
  }
}

function pageDoorHeuristic(u) {
  if (!u || !PAGE_HOSTS.test(u.hostname)) return "";
  return PAGE_PATH.test(u.pathname) ? u.href : "";
}

/** The page is playing something we have no name for: a player fed by
 *  JavaScript (no URL on the wire) or media we did sniff. Either way the
 *  engine may still fetch the page itself — yt-dlp's generic extractor
 *  exists for exactly the sites nobody wrote an extractor for, and with
 *  cookies it is also the route through a login wall. A match only proves
 *  an extractor CLAIMS the URL; no match is not proof of anything. */
function pagePlaysSomething() {
  return MSE || (Array.isArray(ITEMS) && ITEMS.length > 0);
}

async function pageDoor(tab) {
  let u;
  try { u = new URL((tab && tab.url) || ""); } catch (_) { return ""; }
  if (u.protocol !== "http:" && u.protocol !== "https:") return "";
  if (_doorCache.has(u.href)) return _doorCache.get(u.href);
  let out = "";
  const matches = u.href.length <= MATCH_URL_MAX ? await matchUrls([u.href]) : null;
  if (matches !== null) {
    const hit = matches[0];
    out = (hit && hit.extractor) ? u.href : (pagePlaysSomething() ? u.href : "");
  } else {
    out = pageDoorHeuristic(u) || (pagePlaysSomething() ? u.href : "");
  }
  _doorCache.set(u.href, out);
  return out;
}

function syncPageDoorStyle() {
  const btn = $("pagedl");
  if (!btn) return;
  btn.className = emptyLooksJsFed() ? "send" : "ghost wide";
}

async function togglePageDoor() {
  const href = await pageDoor(TAB);
  const box = $("pagedoor"), btn = $("pagedl");
  if (!box || !btn) return;
  box.hidden = !href;
  syncPageDoorStyle();
  if (href && !btn.onclick) btn.onclick = sendPage;
}

async function sendPageUrl(href, btn, { lockAll = true } = {}) {
  if ((lockAll && SENT) || !href || !btn || btn.disabled) return;
  const origText = btn.textContent;
  btn.classList.add("busy");
  btn.disabled = true;
  btn.textContent = t("Sending…");
  status(t("Sending to suravidl…"), "");
  let res = null;
  try {
    // no captured headers: the page is not a media request, and the app's
    // own cookie setting is what makes a private page readable
    res = await api.runtime.sendMessage({ type: "sendToEngine", url: href,
                                          tabId: TAB && TAB.id });
  } catch (e) {
    res = { ok: false, error: String(e) };
  }
  btn.classList.remove("busy");
  if (res && res.ok) {
    if (lockAll) {
      SENT = true;
      setActionButtonsDisabled(true);
      btn.textContent = origText;
    } else {
      btn.textContent = t("Sent");
    }
    status(lockAll
      ? t("✓ Sent — suravidl is fetching the page itself.")
      : t("✓ Sent — suravidl is downloading that link."), "ok");
    api.runtime.sendMessage({ type: "recentJobs" }).then(renderRecent).catch(() => {});
    return;
  }
  btn.disabled = false;
  btn.textContent = origText;
  const why = (res && res.error) || "";
  if (/cannot reach/i.test(why)) setEngine({ ok: false });
  status("✗ " + plainSendError(why), "bad");
}

async function sendPage() {
  const href = await pageDoor(TAB);
  await sendPageUrl(href, $("pagedl"), { lockAll: true });
}

function hidePageLinks() {
  const panel = $("pagelinks"), checking = $("pagelinksChecking"), list = $("pagelinksList");
  if (checking) checking.hidden = true;
  if (list) list.textContent = "";
  if (panel) panel.hidden = true;
}

async function loadPageLinks(tab) {
  const panel = $("pagelinks"), checking = $("pagelinksChecking"), list = $("pagelinksList");
  if (!panel || !checking || !list) return;
  if (!tab || tab.id == null || !api.tabs || typeof api.tabs.sendMessage !== "function") {
    hidePageLinks();
    return;
  }
  if (tab.url && !/^https?:/i.test(tab.url)) {
    hidePageLinks();
    return;
  }
  let reply = null;
  try {
    reply = await api.tabs.sendMessage(tab.id, { type: "pageLinks" });
  } catch (_) {
    reply = null;
  }
  const rawLinks = (reply && Array.isArray(reply.links)) ? reply.links : [];
  const selfNoHash = String((tab && tab.url) || "").split("#")[0];
  const seenUrls = new Set();
  const unique = [];
  for (const item of rawLinks) {
    if (unique.length >= PAGE_LINKS_MAX) break;
    const raw = item && typeof item.url === "string" ? item.url : "";
    let u;
    try { u = new URL(raw); } catch (_) { continue; }
    if (u.protocol !== "http:" && u.protocol !== "https:") continue;
    if (selfNoHash && u.href.split("#")[0] === selfNoHash) continue;
    if (u.href.length > MATCH_URL_MAX || seenUrls.has(u.href)) continue;
    seenUrls.add(u.href);
    const text = String((item && item.text) || "").replace(/\s+/g, " ").trim().slice(0, 80);
    unique.push({ url: u.href, text });
  }
  const batch = unique.slice(0, MATCH_BATCH_MAX);
  if (!batch.length) {
    hidePageLinks();
    return;
  }
  panel.hidden = false;
  checking.textContent = t("Checking links…");
  checking.hidden = false;
  list.textContent = "";

  const matches = await matchUrls(batch.map((l) => l.url));
  checking.hidden = true;
  if (!matches) {
    hidePageLinks();
    return;
  }
  const byUrl = new Map(batch.map((l) => [l.url, l]));
  const matched = [];
  for (const m of matches) {
    if (!m || !m.extractor) continue;
    const item = byUrl.get(m.url);
    if (item) matched.push(item);
  }
  if (!matched.length) {
    hidePageLinks();
    return;
  }
  for (const item of matched) {
    const row = document.createElement("div");
    row.className = "linkrow";
    const meta = document.createElement("div");
    meta.className = "linkmeta";
    const host = jobHost(item.url);
    const title = document.createElement("span");
    title.className = "linktitle";
    const linkLabel = item.text || host || item.url.slice(0, 80);
    title.textContent = linkLabel;
    title.title = item.text || host || item.url;
    const sub = document.createElement("span");
    sub.className = "linkhost";
    sub.textContent = host;
    sub.title = host;
    meta.append(title, sub);
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "ghost linksend";
    btn.textContent = t("Download");
    btn.title = t("Download at best quality");
    if (btn.setAttribute) {
      btn.setAttribute("aria-label", t("Download — {name}", { name: linkLabel }));
    }
    btn.onclick = () => sendPageUrl(item.url, btn, { lockAll: false });
    row.append(meta, btn);
    list.append(row);
  }
  panel.hidden = false;
}

// A poster belongs to the page's one video, not to every find, and it must
// never sit behind a frame that is about to be drawn — a poster behind a
// canvas is exactly the mess reported as a bugged thumbnail (v0.5.29).
// Players also use 1x1 spacer pixels as posters, so ask the image its size.
function applyPoster(node, onLoaded) {
  if (!POSTER || !node || !node.style) return;
  try {
    const img = new Image();
    img.onload = () => {
      if (img.naturalWidth > 2 && img.naturalHeight > 2) {
        node.style.backgroundImage = "url(" + POSTER + ")";
        if (typeof onLoaded === "function") onLoaded();
      }
    };
    img.src = POSTER;
  } catch (_) { /* a picture we cannot read is no picture */ }
}

function clusters(items) {
  const out = [];
  for (const m of items) {
    const at = m.foundAt || 0;
    const key = clusterKey(m);
    const cur = out[out.length - 1];
    if (cur && cur.key === key && cur.last - at <= CLUSTER_GAP) {
      cur.items.push(m);
      cur.last = at;
    } else {
      out.push({ key, last: at, items: [m] });
    }
  }
  for (const c of out) c.items = orderCluster(c.items);
  return out;
}

// The top row is the answer: a manifest first (it is the whole stream), then
// the biggest video, audio last (it is a track of the video, never a choice of
// its own), and only then newest.
function orderCluster(items) {
  const rank = (m) => (roleOf(m.url).role === "master" ? -1
    : /^audio\//.test(m.mime || "") ? 1 : 0);
  const ranks = new Map();
  for (const m of items) ranks.set(m, rank(m));
  return items.slice().sort((a, b) => {
    const ra = ranks.get(a), rb = ranks.get(b);
    if (ra !== rb) return ra - rb;
    if ((b.bytes || 0) !== (a.bytes || 0)) return (b.bytes || 0) - (a.bytes || 0);
    return (b.foundAt || 0) - (a.foundAt || 0);
  });
}

// The biggest video in the newest bunch is the file a person means by "this
// video"; audio-only tracks are never it (a player fetches them alongside).
// A slice the player was still feeding is not a video either: 18 KB of a reel
// wore the tick until the real file arrived, and the download it started was
// broken. With another video to pick from, anything under one frame's worth
// of bytes is not a candidate (v0.5.21).
const MIN_VIDEO_BYTES = 64 * 1024;

function recommend(items) {
  // A manifest is the whole stream, whatever its size says: picking it is
  // picking the video, and the app can still choose a quality inside it.
  const master = items.find((m) => roleOf(m.url).role === "master");
  if (master) return master;
  // A variant playlist is the whole of a video track even when its name says
  // nothing: X serves 720p as MOsW…m3u8 beside fMP4 fragments, and the
  // fragments' known sizes used to win the tick (v0.5.27).
  const playlist = items.find((m) => /\.(m3u8|mpd)(\?|$)/i.test(m.url) &&
    !/^audio\//.test(m.mime || ""));
  if (playlist) return playlist;
  // a collapsed chunk family is an address for one part, never the video:
  // ticking it downloads a slice (v0.5.32)
  const pickable = items.filter((m) => !(m.parts > 1));
  const videos = pickable.filter((m) => /^video\//.test(m.mime || "") && m.bytes > 0);
  const sized = pickable.filter((m) => m.bytes > 0);
  const pool = videos.length ? videos : sized;
  if (!pool.length) return pickable[0] || null;
  const real = pool.filter((m) => m.bytes >= MIN_VIDEO_BYTES);
  return (real.length ? real : pool).reduce((a, b) => (b.bytes > a.bytes ? b : a));
}

function sizeText(bytes) {
  if (!bytes || bytes < 1024) return "";
  const mb = bytes / (1024 * 1024);
  if (mb >= 1024) return (mb / 1024).toFixed(2) + " GB";
  if (mb >= 10) return Math.round(mb) + " MB";
  if (mb >= 1) return mb.toFixed(1).replace(/\.0$/, "") + " MB";
  return Math.max(1, Math.round(bytes / 1024)) + " KB";
}

function kindWord(m) {
  const it = rankMap()[m.url];
  const kind = (it && it.kind) || "";
  if (kind === "manifest") return t("Playlist");
  if (kind === "media") return t("Video");
  if (kind === "segment") return t("Fragment");
  return t("Stream");
}

// A row should say what it IS, not just count. When the URL carries a
// resolution token or a human filename, that is the name ("Big Buck Bunny
// 2019 · 1080p"); plumbing — index, master, segment chunks — never reaches
// the user's eyes. "Video 1, Video 2…" told nobody anything (2026-10-01).
const GENERIC_SEG = /^(index|master|playlist|manifest|media|stream|video|out|live|main|hls|dash|chunklist|init|v|m|a)$/i;

function resToken(text) {
  let m = /(?:^|[^\d])(\d{3,4})p(?:[^\d]|$)/i.exec(text);
  if (m) {
    const n = parseInt(m[1], 10);
    if (n >= 144 && n <= 4320) return n + "p";
  }
  m = /(?:^|[^\w])(4k|8k)(?:[^\w]|$)/i.exec(text);
  return m ? m[1].toUpperCase() : "";
}

function streamName(url) {
  const u = parseUrl(url);
  if (!u) return { name: "", res: "" };
  const res = resToken(u.pathname + " " + u.search);
  const last = u.pathname.split("/").filter(Boolean).pop() || "";
  let seg = last;
  try { seg = decodeURIComponent(last); } catch (_) { /* keep it raw */ }
  let name = seg.replace(/\.[a-z0-9]{1,5}$/i, "")        // drop the file extension
               .replace(/[._-]+/g, " ").replace(/\s+/g, " ").trim();
  if (res) {
    const token = /^[48][kK]$/.test(res) ? res.toLowerCase() : res.replace(/p$/, "") + "p?";
    name = name.replace(new RegExp("(^|\\s)" + token + "(\\s|$)", "i"), " ").trim();
  }
  const flat = /^[\d\s]+$/.test(name) || /^[\da-f]{8,}$/i.test(name);
  if (name.length < 4 || name.length > 46 || GENERIC_SEG.test(name) || flat ||
      /(^|\s)(seg|frag|chunk|part|slice|init)([-\s]|$)/i.test(name)) {
    name = "";
  }
  return { name, res };
}

// What a row IS, read from the URL alone — rank is a pure URL answer and
// the popup has to stay instant. A master names the whole stream; an
// audio path is one track; a resolution token is one variant. "Playlist 1,
// Playlist 2…" told nobody which row to pick (2026-10-16).
const AUDIO_SEG = /^(audio|audios|native|jpn|japanese|eng|english|ind|indo|indonesian|commentary)$/i;
const MASTER_SEG = /^(master|index|playlist|manifest|main|hls|stream)$/i;

const _roleCache = new Map();

function roleOf(url) {
  const hit = _roleCache.get(url);
  if (hit) return hit;
  const u = parseUrl(url);
  let out;
  if (!u) {
    out = { role: "other" };
  } else {
    const path = u.pathname;
    if (!/\.(m3u8|mpd)$/i.test(path) && !/(master|manifest|playlist)/i.test(path)) {
      out = { role: "other" };
    } else {
      const last = (path.split("/").filter(Boolean).pop() || "")
        .replace(/\.[a-z0-9]{1,5}$/i, "").replace(/[._-]+/g, " ");
      if (/\/audio?s?\//i.test(path) || AUDIO_SEG.test(last)) {
        out = { role: "audio", name: last };
      } else if (MASTER_SEG.test(last)) {
        out = { role: "master" };
      } else {
        const res = resToken(last);
        out = res ? { role: "variant", res } : { role: "playlist", name: last };
      }
    }
  }
  if (_roleCache.size > 500) _roleCache.clear();
  _roleCache.set(url, out);
  return out;
}

// The engine read the manifests themselves: a variant's resolution, an audio
// rendition's name. That beats anything the URL can say (v0.47.3).
function resFromResolution(r) {
  const m = /^\d+x(\d+)$/.exec(String(r || ""));
  return m ? m[1] + "p" : "";
}

function shapeChild(url) {
  ensureShapeIndex();
  return _shapeChildren.get(url) || { role: "", res: "", name: "" };
}

function shapeMaster(url) {
  ensureShapeIndex();
  return _shapeMasters.get(url) || null;
}

// The raw-link door's face: a chain, drawn rather than typed — no font on
// any of the three platforms carries a link glyph reliably (v0.5.26).
let _linkGlyphTpl = null;
function linkGlyph() {
  try {
    if (typeof document.createElementNS !== "function") return null;
    if (_linkGlyphTpl && typeof _linkGlyphTpl.cloneNode === "function") {
      return _linkGlyphTpl.cloneNode(true);
    }
    const ns = "http://www.w3.org/2000/svg";
    const svg = document.createElementNS(ns, "svg");
    svg.setAttribute("viewBox", "0 0 24 24");
    svg.setAttribute("width", "12");
    svg.setAttribute("height", "12");
    svg.setAttribute("fill", "none");
    svg.setAttribute("stroke", "currentColor");
    svg.setAttribute("stroke-width", "2.2");
    svg.setAttribute("stroke-linecap", "round");
    svg.setAttribute("aria-hidden", "true");
    const a = document.createElementNS(ns, "path");
    a.setAttribute("d", "M10.5 13.5a4 4 0 0 0 6 0l3-3a4 4 0 0 0-6-6l-1 1");
    const b = document.createElementNS(ns, "path");
    b.setAttribute("d", "M13.5 10.5a4 4 0 0 0-6 0l-3 3a4 4 0 0 0 6 6l1-1");
    svg.append(a, b);
    _linkGlyphTpl = svg;
    return typeof svg.cloneNode === "function" ? svg.cloneNode(true) : svg;
  } catch (_) {
    return null;   // a shell without SVG still gets the word
  }
}

function streamLabel(m) {
  const child = shapeChild(m.url);
  if (child.role === "variant" && child.res) return t("Video") + " · " + child.res;
  if (child.role === "audio") return t("Audio") + (child.name ? " · " + child.name : "");
  const role = roleOf(m.url);
  if (role.role === "master") return t("All qualities");
  if (role.role === "audio") return role.name ? t("Audio") + " · " + role.name : t("Audio");
  const info = streamName(m.url);
  // The response knows what the URL does not: an audio-only track is not a
  // lower-quality video, and calling it one made the list lie (v0.5.20).
  if (/^audio\//.test(m.mime || "")) {
    return info.name ? t("Audio") + " · " + info.name : t("Audio");
  }
  const base = info.name || kindWord(m);
  const line = info.res ? base + " · " + info.res : base;
  // one row for a whole segmented stream: the parts are not separate videos
  return m.parts > 1 ? line + " · " + t("{n} parts", { n: m.parts }) : line;
}

// When the list has exactly one master, the other playlists on its origin
// are that stream's parts: variants and audio tracks. They fold under the
// master row — picking the master is picking the whole stream (best video
// plus its audio), which is what "download this video" means.
function groupRows(vis) {
  const roles = vis.map((m) => roleOf(m.url));
  const masters = [];
  roles.forEach((r, i) => { if (r.role === "master") masters.push(i); });
  if (masters.length !== 1) return null;
  const mi = masters[0];
  const mu = parseUrl(vis[mi].url);
  if (!mu) return null;
  const origin = mu.origin;
  const parts = [];
  const rest = [];
  vis.forEach((m, i) => {
    if (i === mi) return;
    const r = roles[i];
    const u = parseUrl(m.url);
    const same = !!u && u.origin === origin;
    if (same && (r.role === "variant" || r.role === "audio" || r.role === "playlist")) {
      parts.push({ m, role: r });
    } else {
      rest.push({ m, role: r });
    }
  });
  if (!parts.length) return null;
  return { master: vis[mi], role: roles[mi], parts, rest };
}

function checkedUrls() {
  return INPUTS.filter((i) => i.checked).map((i) => i.value);
}

// The quality door's pick: the first ticked row — the app's chooser is for
// ONE stream, and the list order is the reading order. When no checkbox list
// is shown (single video), fall back to that lone visible item.
function primaryUrl() {
  if (!INPUTS.length) return (visibleItems()[0] || {}).url || "";
  return checkedUrls()[0] || "";
}

function setActionButtonsDisabled(disabled) {
  if ($("send")) $("send").disabled = disabled;
  if ($("quick")) $("quick").disabled = disabled;
  if ($("pagedl") && (disabled || !SENT)) $("pagedl").disabled = disabled;
  const cardsBox = $("cards");
  if (!cardsBox) return;
  if (typeof cardsBox.querySelectorAll === "function") {
    cardsBox.querySelectorAll("button").forEach((b) => { b.disabled = disabled; });
    return;
  }
  for (const card of cardsBox.children || []) {
    for (const meta of card.children || []) {
      for (const acts of meta.children || []) {
        for (const b of acts.children || []) {
          if (b && b.tagName === "button" && "disabled" in b) b.disabled = disabled;
        }
      }
    }
  }
}

// The doors re-label themselves as the ticks change: one find is a download,
// several are a batch. When rows exist and zero are checked, both doors lock.
function refreshDoors() {
  const n = checkedUrls().length;
  const noneChecked = INPUTS.length > 0 && n === 0;
  const locked = SENT || noneChecked;
  const sendBtn = $("send");
  if (sendBtn && !sendBtn.classList.contains("busy")) sendBtn.disabled = locked;
  const quick = $("quick");
  if (quick) {
    if (!quick.classList.contains("busy")) quick.disabled = locked;
    quick.textContent = noneChecked
      ? t("Select at least one stream")
      : n > 1
        ? t("Queue all {n} at best quality", { n: n })
        : t("Quick download — best quality");
  }
  const all = $("allbtn");
  if (all) {
    all.hidden = INPUTS.length <= 1;
    const every = INPUTS.length > 0 && INPUTS.every((i) => i.checked);
    all.textContent = every ? t("Select none") : t("Select all");
    all.setAttribute("aria-pressed", String(every));
  }
}

// The two doors: "quality" hands the find over (the app opens on the format
// list); "quick" queues the best quality right now — no window, no choosing.
async function send(url, mode, audio, triggerBtn) {
  if (SENT || !url) return;
  if (!triggerBtn && INPUTS.length > 0 && checkedUrls().length === 0) return;
  // The page URL only names THIS video when the page holds one: on a feed it
  // names the feed, and a retry through it would fetch a stranger. The engine
  // uses it only when the download lands silent.
  const pageUrl = clusters(visibleItems()).length === 1 ? (await pageDoor(TAB)) : "";
  const quick = mode === "quick";
  const picks = quick && !triggerBtn ? checkedUrls() : [];
  const single = !quick || picks.length <= 1;
  const btn = triggerBtn || (quick ? $("quick") : $("send"));
  const origText = btn ? btn.textContent : "";
  if (btn) {
    btn.classList.add("busy");
    btn.textContent = t("Sending…");
  }
  setActionButtonsDisabled(true);
  status(t("Sending to suravidl…"), "");
  let res = null;
  try {
    res = await api.runtime.sendMessage(quick
      ? (single
          // the feed's soundtrack rides with the picture: one job, one
          // playable file, no silent download (v0.5.24)
          ? { type: "sendToEngine", url: picks[0] || url, audioUrl: (audio || ""),
              pageUrl, tabId: TAB && TAB.id }
          : { type: "sendBatch", urls: picks, tabId: TAB && TAB.id })
      : {
          type: "sendHandoff",
          url,
          // each find's slice fallback rides after the canonical addresses:
          // the engine prefers the whole file and still has the address the
          // player itself used if the CDN refuses it (v0.5.21)
          urls: visibleItems().map((m) => m.url)
            .concat(visibleItems().filter((m) => m.alt).map((m) => m.alt)).slice(0, 20),
          tabUrl: (TAB && TAB.url) || "",
          tabId: TAB && TAB.id,
        });
  } catch (e) {
    res = { ok: false, error: String(e) };
  }
  if (res && res.ok) {
    SENT = true;
    if (btn) {
      btn.classList.remove("busy");
      btn.textContent = triggerBtn ? t("Sent") : origText;
    }
    const sentLine = quick
      ? (single
          ? t("✓ Sent — suravidl is downloading it in best quality.")
          : t("✓ Sent — {n} downloading at best quality.", { n: res.queued })
            + (res.skipped ? " " + t("{n} skipped.", { n: res.skipped }) : ""))
      : res.mode === "job"
        ? t("✓ Sent — this suravidl build downloads it straight away.")
        : t("✓ Sent — choose the quality in suravidl.");
    status(sentLine, "ok");
    // the mirror catches up too, so the open moment shows the new job
    api.runtime.sendMessage({ type: "recentJobs" }).then(renderRecent).catch(() => {});
    // long enough for the line to be read (and announced), then get out of the way
    setTimeout(() => { try { window.close(); } catch (_) { /* not a popup */ } }, 2400);
  } else {
    if (btn) {
      btn.classList.remove("busy");
      btn.textContent = origText;
    }
    setActionButtonsDisabled(false);
    refreshDoors();
    // the background's reasons are written for a console, not a person: say
    // the plain sentence, and only mark the engine unreachable when it is
    const why = (res && res.error) || "";
    if (/cannot reach/i.test(why)) setEngine({ ok: false });
    status("✗ " + plainSendError(why), "bad");
  }
}

// One plain sentence per failure kind — no addresses, no status codes.
function plainSendError(why) {
  if (/cannot reach/i.test(why)) return t("Couldn't reach suravidl — open the app, then try again.");
  if (/refused the token/i.test(why))
    return t("suravidl didn't accept the saved token — open Engine settings and paste the current one.");
  if (/^engine \d/i.test(why)) return t("suravidl couldn't read this one — the app knows why.");
  return t("something went wrong sending it — try again.");
}

function status(text, kind) {
  const el = $("status");
  el.textContent = text;
  el.className = "status" + (kind ? " " + kind : "");
  if (text && typeof el.scrollIntoView === "function") {
    el.scrollIntoView({ block: "nearest" });
  }
  // the region is always present (screen readers announce display:none
  // unhides unreliably); the stylesheet hides it while it is empty
}

// A feed plays one video and fetches the next one early, so the newest
// network find is usually NOT the video on screen — the tick used to land on
// the upcoming reel, and the download felt random. Nothing in the URLs or the
// timings separates the two, so the popup stops guessing: one card per video,
// drawn from the file itself, and nothing is picked until a person picks
// (v0.5.22).
const MAX_CARDS = 10;

function clockText(sec) {
  if (!isFinite(sec) || sec <= 0) return "";
  const s = Math.round(sec);
  return Math.floor(s / 60) + ":" + String(s % 60).padStart(2, "0");
}

// A frame from the file itself. The CDN's frame is cross-origin and would
// taint the canvas, so the first 640 KB are fetched with the page's own
// cookies and played from a blob: same-origin, drawable, and a working URL is
// proof the card can be downloaded at all.
async function cardFrame(url) {
  if (typeof HTMLVideoElement === "undefined" || typeof fetch !== "function") return null;
  if (typeof URL === "undefined" || !URL.createObjectURL) return null;
  let obj = "";
  const drop = () => { if (obj) URL.revokeObjectURL(obj); };
  try {
    const res = await fetch(url, {
      credentials: "include", cache: "force-cache",
      headers: { Range: "bytes=0-655359" },
    });
    if (!res || (!res.ok && res.status !== 206)) { drop(); return null; }
    const part = await res.blob();
    if (!part || !part.size) { drop(); return null; }
    obj = URL.createObjectURL(new Blob([part], { type: "video/mp4" }));
    const v = document.createElement("video");
    v.muted = true;
    v.playsInline = true;
    v.preload = "auto";
    v.src = obj;
    const meta = await new Promise((resolve) => {
      const t = setTimeout(() => resolve(false), 5000);
      v.onloadedmetadata = () => { clearTimeout(t); resolve(true); };
      v.onerror = () => { clearTimeout(t); resolve(false); };
    });
    if (!meta) { drop(); return null; }
    const dur = v.duration;
    const at = Math.min(Math.max(dur / 3, 0.1), 1.5);
    await new Promise((resolve) => {
      const t = setTimeout(resolve, 4000);
      v.onseeked = () => { clearTimeout(t); resolve(); };
      try { v.currentTime = at; } catch (_) { clearTimeout(t); resolve(); }
    });
    const c = document.createElement("canvas");
    c.width = 240;
    c.height = 135;
    const ctx = c.getContext && c.getContext("2d");
    if (!ctx) { drop(); return { shot: "", dur }; }
    const vw = v.videoWidth || 16;
    const vh = v.videoHeight || 9;
    const scale = Math.max(c.width / vw, c.height / vh);
    const dw = vw * scale;
    const dh = vh * scale;
    ctx.drawImage(v, (c.width - dw) / 2, (c.height - dh) / 2, dw, dh);
    return { shot: c.toDataURL("image/jpeg", 0.72), dur };
  } catch (_) {
    drop();
    return null;
  } finally {
    if (obj) setTimeout(drop, 4000);
  }
}

// One video on the page: its own frame above the rows, with its duration.
// The same fetch that draws it also proves the URL plays (v0.5.26).
function showOne(m) {
  const ov = $("onevideo");
  if (!ov || !m) return;
  const size = sizeText(m.bytes);
  // Keep empty #onevideo collapsed when size, frame, and poster are all absent.
  ov.hidden = !size;
  $("onemeta").textContent = size;
  cardFrame(m.url).then((got) => {
    if ($("cards") && !$("cards").hidden) return;
    if (got && got.shot && $("onethumb").style) {
      $("onethumb").style.backgroundImage = "url(" + got.shot + ")";
      ov.hidden = false;
    } else {
      applyPoster($("onethumb"), () => {
        if (!($("cards") && !$("cards").hidden)) ov.hidden = false;
      });
    }
    if (!got) return;
    if (got.dur) {
      $("onemeta").textContent = clockText(got.dur) + (size ? " · " + size : "");
      ov.hidden = false;
    }
  }).catch(() => {});
}

function renderCards(groups) {
  const box = $("cards");
  if (!box) return;
  box.textContent = "";
  box.hidden = false;
  groups.slice(0, MAX_CARDS).forEach((c, i) => {
    const best = recommend(c.items);
    if (!best) return;
    const card = document.createElement("div");
    card.className = "card";
    const thumb = document.createElement("span");
    thumb.className = "thumb";
    const meta = document.createElement("span");
    meta.className = "cmeta";
    const line = document.createElement("span");
    line.className = "cline";
    const size = sizeText(best.bytes);
    const labelName = (i === 0 ? t("Newest") : t("Earlier")) + (size ? " · " + size : "");
    line.textContent = labelName;
    line.title = labelName;
    // both doors stay, on the video this card names: the quick one takes the
    // best quality straight away, the other opens the app's chooser. A feed
    // answers the first; a page with real formats needs the second (v0.5.25)
    const acts = document.createElement("span");
    acts.className = "cacts";
    const dl = document.createElement("button");
    dl.type = "button";
    dl.className = "cdl";
    dl.textContent = t("Download");
    if (dl.setAttribute) {
      dl.setAttribute("aria-label", t("Download — {name}", { name: labelName }));
    }
    const track = c.items.find((m) => /^audio\//.test(m.mime || ""));
    dl.onclick = () => send(best.url, "quick", track && track.url, dl);
    const q = document.createElement("button");
    q.type = "button";
    q.className = "cqual";
    q.textContent = t("Quality");
    if (q.setAttribute) {
      q.setAttribute("aria-label", t("Quality — {name}", { name: labelName }));
    }
    q.onclick = () => send(best.url, "quality", undefined, q);
    acts.append(dl, q);
    meta.append(line, acts);
    card.append(thumb, meta);
    box.append(card);
    cardFrame(best.url).then((got) => {
      if (!got) return;
      if (got.shot && thumb.style) thumb.style.backgroundImage = "url(" + got.shot + ")";
      if (got.dur) {
        const nextName = clockText(got.dur) + (size ? " · " + size : "");
        line.textContent = nextName;
        line.title = nextName;
        if (dl.setAttribute) dl.setAttribute("aria-label", t("Download — {name}", { name: nextName }));
        if (q.setAttribute) q.setAttribute("aria-label", t("Quality — {name}", { name: nextName }));
      }
    }).catch(() => {});
  });
}

function emptyLooksJsFed() {
  return MSE && !ITEMS.length;
}

function isNonWebTab(tab) {
  if (!tab || !tab.url) return false;
  try {
    const proto = new URL(tab.url).protocol;
    return proto !== "http:" && proto !== "https:";
  } catch (_) {
    return true;
  }
}

function renderEmptyState() {
  const head = $("emptyHead"), sub = $("emptySub"), rescan = $("rescan");
  if (isNonWebTab(TAB)) {
    if (head) head.textContent = t("Open a webpage with a video to detect it here.");
    if (sub) { sub.textContent = ""; sub.hidden = true; }
    if (rescan) rescan.hidden = true;
  } else if (emptyLooksJsFed()) {
    if (head) head.textContent = t("This player streams through JavaScript");
    if (sub) {
      sub.textContent = t("The extension can only offer files the page fetches as addresses. Let the app fetch the page itself — the button below does that.");
      sub.hidden = false;
    }
    if (rescan) rescan.hidden = false;
  } else {
    if (head) head.textContent = t("Nothing playing yet");
    if (sub) {
      sub.textContent = t("If this page has a video, play it for a moment, then press Check again.");
      sub.hidden = false;
    }
    if (rescan) rescan.hidden = false;
  }
  syncPageDoorStyle();
}

function render() {
  const vis = visibleItems();
  $("found").hidden = vis.length === 0;
  $("empty").hidden = vis.length > 0;
  // a JS-fed player or non-web tab leaves nothing to list
  renderEmptyState();
  if (!vis.length) return;

  if (TAB && TAB.url) {
    let host = "";
    try { host = new URL(TAB.url).hostname.replace(/^www\./, ""); } catch (_) { /* opaque tab */ }
    if (host) {
      $("site").hidden = false;
      $("hostline").textContent = host;
      $("hostline").title = host;
      if (TAB.favIconUrl) {
        $("favicon").onerror = () => { $("favicon").hidden = true; };
        $("favicon").src = TAB.favIconUrl;
        $("favicon").hidden = false;
      } else {
        $("favicon").hidden = true;
      }
    }
  }

  const many = vis.length > 1;
  $("headline").textContent = many
    ? t("{n} streams found on this page", { n: vis.length })
    : t("Video found on this page");
  $("subline").textContent = many
    ? t("Tick the ones you want — queue them all at best, or choose quality for the first in the app.")
    : t("The quality picker is in the app — suravidl opens ready to choose.");

  const group = $("pickgroup");
  group.hidden = !many;
  const grouped = groupRows(vis);

  // A feed leaves one cluster per video, and which of them is on screen is
  // not knowable from the network. With more than one, the pick belongs to a
  // person: cards with a frame and a duration, nothing ticked (v0.5.22).
  const clustered = many && !grouped ? clusters(vis) : null;
  const pickable = clustered
    ? clustered.filter((c) => c.items.some((m) => !/^audio\//.test(m.mime || "")))
    : [];
  // the page's own audio track rides the quick door here too: on HLS the
  // picture and the sound are separate playlists (v0.5.27)
  const aud = vis.find((m) => /^audio\//.test(m.mime || ""));
  $("send").onclick = () => send(primaryUrl(), "quality");
  $("quick").onclick = () => send(primaryUrl(), "quick", aud && aud.url);
  if (pickable.length > 1) {
    INPUTS = [];
    $("streams").textContent = "";
    group.hidden = true;
    $("send").hidden = true;
    $("quick").hidden = true;
    $("foldline").hidden = true;
    $("onevideo").hidden = true;
    $("headline").textContent = t("{n} videos found on this page", { n: pickable.length });
    $("subline").textContent =
      t("Pick the one you are watching — the newest find is often the next reel.");
    if ($("cardhint")) $("cardhint").hidden = false;
    renderCards(pickable);
    refreshDoors();
    return;
  }
  $("send").hidden = false;
  $("quick").hidden = false;
  $("cards").hidden = true;
  if ($("cardhint")) $("cardhint").hidden = true;

  const box = $("streams");
  const prevChecked = USER_TOUCHED_TICKS ? new Set(checkedUrls()) : null;
  box.textContent = "";
  INPUTS = [];
  if (many) {
    // quiet rows, no URLs on their face: each row is named (resolution or
    // filename when the URL offers one, the kind word when it doesn't), and
    // an ordinal only when two names still read the same. The URL door on
    // the right unfolds the raw link for anyone who wants it.
    // Rows say what they are; a master's parts fold beneath it and unfold
    // on demand (SHOW_PARTS). The master row carries the summary, so one
    // glance answers "which one do I pick?" — the top, checked row.
    const rows = [];
    let pickUrl = "";
    let foldCount = 0;
    if (grouped && !SHOW_PARTS) {
      const sm = shapeMaster(grouped.master.url);
      const quals = sm
        ? [...new Set((sm.variants || []).map((v) => resFromResolution(v.res)).filter(Boolean))]
        : [...new Set(grouped.parts.filter((p) => p.role.res).map((p) => p.role.res))];
      const audio = (sm ? (sm.audio || []).length : 0) ||
        grouped.parts.filter((p) => p.role.role === "audio").length;
      const detailParts = [];
      if (quals.length) detailParts.push(quals.join(" "));
      if (audio) detailParts.push(t("{n} audio", { n: audio }));
      rows.push({ m: grouped.master, label: streamLabel(grouped.master),
                  detail: detailParts.join(" · "), parts: grouped.parts.length });
      for (const x of grouped.rest) rows.push({ m: x.m, label: streamLabel(x.m) });
      pickUrl = grouped.master.url;
      if (grouped.rest.length === 0) {
        $("headline").textContent = t("Video found on this page");
        $("subline").textContent =
          t("The quality picker is in the app — suravidl opens ready to choose.");
      }
    } else if (grouped) {
      rows.push({ m: grouped.master, label: streamLabel(grouped.master) });
      for (const p of grouped.parts) {
        rows.push({ m: p.m, label: streamLabel(p.m), part: true });
      }
      for (const x of grouped.rest) rows.push({ m: x.m, label: streamLabel(x.m) });
      rows.push({ toggle: "hide" });
      pickUrl = grouped.master.url;
    } else {
      // A feed leaves several videos in one list: the finds that arrived
      // together are one video's streams, and the newest bunch is the one on
      // screen. The rest fold away, so the top row is the answer rather than
      // a lucky guess (v0.5.20).
      const cl = clustered || clusters(vis);
      const newest = cl[0] ? cl[0].items : [];
      // The fold line lives OUTSIDE the scrolling list: inside it, it sat
      // below the fold and nobody ever saw that older finds were there.
      foldCount = cl.length > 1 && !SHOW_OLDER
        ? cl.slice(1).reduce((n, c) => n + c.items.length, 0) : 0;
      if (cl.length > 1 && !SHOW_OLDER) {
        for (const m of newest) rows.push({ m, label: streamLabel(m) });
      } else {
        cl.forEach((c, i) => {
          if (i > 0) rows.push({ divider: t("Earlier on this page") });
          for (const m of c.items) rows.push({ m, label: streamLabel(m) });
        });
      }
      pickUrl = (recommend(newest) || {}).url || "";
      // Only parts are known: a download here would be one chunk of a film,
      // so the doors step aside and the page door below is the route (v0.5.32)
      $("send").hidden = !pickUrl;
      $("quick").hidden = !pickUrl;
    }
    const counts = {};
    for (const r of rows) if (r.label) counts[r.label] = (counts[r.label] || 0) + 1;
    const seen = {};
    const outNodes = [];
    for (const r of rows) {
      if (r.divider) {
        const line = document.createElement("div");
        line.className = "earlier";
        line.textContent = r.divider;
        outNodes.push(line);
        continue;
      }
      if (r.toggle) {
        const line = document.createElement("div");
        line.className = "partsline";
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "partstoggle";
        btn.textContent = t("Hide the separate streams");
        btn.onclick = () => { SHOW_PARTS = false; render(); };
        line.append(btn);
        outNodes.push(line);
        continue;
      }
      const m = r.m;
      seen[r.label] = (seen[r.label] || 0) + 1;
      const suffix = counts[r.label] > 1 ? " " + seen[r.label] : "";
      const row = document.createElement("div");
      row.className = "stream" + (r.part ? " part" : "");
      const pick = document.createElement("label");
      pick.className = "pickline";
      const input = document.createElement("input");
      input.type = "checkbox";
      input.name = "stream";
      input.value = m.url;
      input.checked = prevChecked ? prevChecked.has(m.url) : (m.url === pickUrl);
      input.onchange = () => {
        USER_TOUCHED_TICKS = true;
        refreshDoors();
      };
      INPUTS.push(input);
      const say = document.createElement("span");
      say.className = "ssay";
      const size = sizeText(m.bytes);
      say.textContent = r.label + suffix + (size ? " · " + size : "");
      say.title = r.detail ? say.textContent + " — " + r.detail : say.textContent;
      pick.append(input, say);
      if (m.url === pickUrl && !r.part) {
        const best = document.createElement("span");
        best.className = "best";
        best.textContent = t("best");
        pick.append(best);
      }
      if (r.detail) {
        const detail = document.createElement("span");
        detail.className = "sdetail";
        detail.textContent = r.detail;
        detail.title = r.detail;
        pick.append(detail);
      }
      const raw = document.createElement("pre");
      raw.className = "raw";
      const isOpen = OPEN_RAW_URLS.has(m.url);
      raw.hidden = !isOpen;
      raw.textContent = m.url;
      if (isOpen) row.classList.add("open");
      const more = document.createElement("button");
      more.type = "button";
      more.className = "more icon";
      // a link glyph says "the raw address" at a glance; the word "URL"
      // read as another action next to Download (v0.5.26)
      const glyph = linkGlyph();
      if (glyph) more.append(glyph); else more.textContent = "URL";
      more.setAttribute("aria-expanded", String(isOpen));
      more.setAttribute("aria-label",
        t("Show the raw link — {name}", { name: say.textContent }));
      more.onclick = () => {
        const opening = raw.hidden;
        raw.hidden = !opening;
        row.classList.toggle("open", opening);
        if (opening) OPEN_RAW_URLS.add(m.url);
        else OPEN_RAW_URLS.delete(m.url);
        more.setAttribute("aria-expanded", String(opening));
        if (opening && raw.scrollIntoView) raw.scrollIntoView({ block: "nearest" });
      };
      row.append(pick, more, raw);
      outNodes.push(row);
      if (r.parts) {
        const line = document.createElement("div");
        line.className = "partsline";
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "partstoggle";
        btn.textContent = t("Show the {n} separate streams", { n: r.parts });
        btn.onclick = () => { SHOW_PARTS = true; render(); };
        line.append(btn);
        outNodes.push(line);
      }
    }
    for (let k = 0; k < outNodes.length; k += 200) {
      box.append(...outNodes.slice(k, k + 200));
    }
    // the headline counts the video on screen, not the whole page: with the
    // older finds folded away, "20 streams" described a list nobody could see
    if (foldCount) {
      $("headline").textContent = t("This video — {n} streams", { n: rows.length });
    }
    // the fold line, outside the scroll box so it is always in sight
    const fold = $("foldline");
    if (fold) {
      fold.textContent = "";
      fold.hidden = foldCount === 0;
      if (foldCount) {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "partstoggle";
        btn.textContent = foldCount === 1
          ? t("Show 1 earlier find on this page")
          : t("Show {n} earlier finds on this page", { n: foldCount });
        btn.onclick = () => { SHOW_OLDER = true; render(); };
        fold.append(btn);
      }
    }
    const first = box.querySelector("input");
    // Something is always ticked — both doors need a pick — but the tick is a
    // recommendation now, not list position: the newest video's biggest file
    // (v0.5.20). Before this, a feed page pre-ticked the OLDEST find, which is
    // usually the video that already finished playing.
    if (first && !prevChecked && !INPUTS.some((i) => i.checked)) first.checked = true;
    const all = $("allbtn");
    if (all) {
      all.onclick = () => {
        USER_TOUCHED_TICKS = true;
        const every = INPUTS.length > 0 && INPUTS.every((i) => i.checked);
        for (const i of INPUTS) i.checked = !every;
        refreshDoors();
      };
    }
    const shown = rows.find((r) => r.m && r.m.url === pickUrl) || rows.find((r) => r.m);
    showOne((shown && shown.m) || vis[0]);
  } else {
    showOne(vis[0]);
  }

  refreshDoors();
}

// The mirror (v0.5.12): the engine's honest states and notes, at the door
// the jobs came through. Same words the app uses; a note renders with the
// same ⓘ the queue cards wear — a finished download that had to compromise
// must say so wherever it is seen.
const STATE_WORD = {
  queued: "Queued",
  downloading: "Downloading",
  merging: "Finalizing",
  completed: "Done",
  failed: "Failed",
  error: "Failed",
  stopped: "Stopped",
  cancelled: "Cancelled",
  paused: "Paused",
  interrupted: "Interrupted",
};

const ACTIONABLE_STATES = new Set([
  "failed", "error", "interrupted", "queued", "downloading", "merging",
]);

function jobHost(url) {
  try { return new URL(url).hostname.replace(/^www\./, ""); } catch (_) { return ""; }
}

function renderRecent(rec) {
  LAST_RECENT = rec;
  const plate = $("recent");
  const list = $("recentList");
  if (!plate || !list) return;
  const jobs = (rec && rec.ok && rec.jobs) || [];
  list.textContent = "";
  plate.hidden = jobs.length === 0;
  if (!jobs.length) return;
  for (const j of jobs) {
    const label = j.title || jobHost(j.url) || t("Stream");
    const statusKey = j.status || "queued";
    const clickable = ACTIONABLE_STATES.has(statusKey);
    const row = document.createElement(clickable ? "button" : "div");
    if (clickable) {
      row.type = "button";
      row.className = "recent-row st-" + statusKey + " is-link";
      row.title = t("Open suravidl");
      if (row.setAttribute) {
        row.setAttribute("aria-label", t("Open suravidl — {name}", { name: label }));
      }
      row.onclick = () => openSuravidl();
    } else {
      row.className = "recent-row st-" + statusKey;
    }
    const dot = document.createElement("span");
    dot.className = "rdot";
    const name = document.createElement("span");
    name.className = "rname";
    name.textContent = label;
    name.title = label;
    const state = document.createElement("span");
    state.className = "rstate";
    state.textContent = t(STATE_WORD[j.status] || "Queued");
    row.append(dot, name, state);
    list.append(row);
    const isFailed = statusKey === "failed" || statusKey === "error" || statusKey === "interrupted";
    const noteText = j.note || (isFailed && j.error) || "";
    if (noteText) {
      const note = document.createElement("div");
      note.className = "rnote";
      note.textContent = "\u24d8 " + noteText;
      note.title = noteText;
      list.append(note);
    }
  }
}

function openTabFallback(base) {
  if (!base) return;
  if (api && api.tabs && typeof api.tabs.create === "function") {
    api.tabs.create({ url: base });
  } else if (typeof window !== "undefined" && typeof window.open === "function") {
    window.open(base, "_blank", "noopener");
  }
}

async function openSuravidl() {
  const base = ENGINE_BASE;
  try {
    if (api && api.runtime && typeof api.runtime.sendMessage === "function") {
      const res = await api.runtime.sendMessage({ type: "focusApp" });
      if (res && res.ok) return;
    }
  } catch (_) { /* fall through to browser tab */ }
  openTabFallback(base);
}

function renderOldExt(state) {
  const head = $("oldextHead"), say = $("oldextSay"), hint = $("oldextHint");
  if (OLDEXT_MODE === "app") {
    if (head) head.textContent = t("The suravidl app needs an update");
    if (say) {
      say.textContent = t("This extension is newer than the app (v{v}). Update the app from its own window.",
                          { v: (state && state.version) || "?" });
    }
    if (hint) hint.textContent = t("Update suravidl from its own window — then reopen this popup.");
  } else if (OLDEXT_MODE === "ext") {
    const mine = (api.runtime.getManifest && api.runtime.getManifest().version) || "";
    if (head) head.textContent = t("This extension is older than the app");
    if (say) {
      say.textContent = t("This copy is v{v}; the app needs v{min} or newer.",
                          { v: mine || "?", min: (state && state.minExtension) || "?" });
    }
    if (hint) {
      hint.textContent = t("Update it where you installed it — the browser's extensions page, or the store — then reopen the popup.");
    }
  }
}

function repaintLanguage() {
  applyI18n();
  if (LAST_ENGINE_STATE) setEngine(LAST_ENGINE_STATE);
  if (LAST_RECENT) {
    try { renderRecent(LAST_RECENT); } catch (_) { /* ignore */ }
  }
  if (OLDEXT_MODE) renderOldExt(LAST_ENGINE_STATE);
  if ($("found") && $("empty") && (!$("found").hidden || !$("empty").hidden)) {
    render();
  }
  if ($("pagedoor") && !$("pagedoor").hidden) syncPageDoorStyle();
  const linkBtns = $("pagelinksList") && $("pagelinksList").children;
  if (linkBtns && linkBtns.length) {
    for (const row of linkBtns) {
      const btn = row.children && row.children[1];
      if (!btn) continue;
      btn.textContent = btn.disabled ? t("Sent") : t("Download");
      btn.title = t("Download at best quality");
    }
  }
}

function setEngine(state) {
  LAST_ENGINE_STATE = state;
  const chip = $("engine");
  if (state && state.ok) {
    ENGINE_BASE = String(state.url || ENGINE_BASE || "").replace(/\/$/, "");
    chip.className = "engine ok";
    chip.disabled = false;
    chip.title = t("Open suravidl");
    if (chip.setAttribute) {
      chip.setAttribute("aria-label", t("suravidl engine ready — Open suravidl"));
    }
    $("engineText").textContent = t("engine ready");
  } else {
    chip.className = "engine down";
    chip.disabled = true;
    chip.title = "";
    if (chip.setAttribute) chip.setAttribute("aria-label", t("not running"));
    $("engineText").textContent = t("not running");
  }
}

const engineChip = $("engine");
if (engineChip) {
  engineChip.onclick = () => {
    if (ENGINE_BASE) openSuravidl();
  };
}

const opts = $("optsLink");
if (opts) {
  opts.onclick = (e) => {
    e.preventDefault();
    api.runtime.openOptionsPage();
  };
}
$("retry").onclick = () => location.reload();
$("rescan").onclick = async () => {
  const btn = $("rescan");
  if (btn) btn.disabled = true;
  try {
    if (TAB && TAB.id != null && api.tabs && typeof api.tabs.sendMessage === "function") {
      await Promise.race([
        Promise.resolve(api.tabs.sendMessage(TAB.id, { type: "rescan" })).catch(() => {}),
        new Promise((r) => setTimeout(r, 400)),
      ]);
      await new Promise((r) => setTimeout(r, 150));
    }
  } catch (_) { /* tab may block content scripts */ }
  location.reload();
};

(async () => {
  // Apply an explicit stored language immediately before first paint.
  let extLangPref = "auto";
  try {
    if (api.storage && api.storage.local && typeof api.storage.local.get === "function") {
      const got = await api.storage.local.get({ extLang: "auto" });
      extLangPref = normalizeExtLang(got && got.extLang);
    }
  } catch (_) { /* keep default */ }
  if (extLangPref === "en" || extLangPref === "id") {
    if (setLang(extLangPref)) applyI18n();
  }
  const [tab] = await api.tabs.query({ active: true, currentWindow: true });
  TAB = tab || null;
  const state = await api.runtime.sendMessage({ type: "engineState" });
  setEngine(state);
  if (!tab || !state || !state.ok) {
    // engine down wins: one thing to fix beats a list you cannot send
    $("down").hidden = false;
    $("found").hidden = true;
    $("empty").hidden = true;
    $("pagedoor").hidden = true;
    hidePageLinks();
    return;
  }
  // If following the app, kick off a short guarded language lookup without
  // blocking the first paint; repaint cleanly if the app prefers the other locale.
  if (extLangPref === "auto" && state.hasToken !== false &&
      api.runtime && typeof api.runtime.sendMessage === "function") {
    Promise.resolve(api.runtime.sendMessage({ type: "appLanguage", timeoutMs: 800 }))
      .then((res) => {
        if (res && (res.lang === "en" || res.lang === "id") && setLang(res.lang)) {
          repaintLanguage();
        }
      })
      .catch(() => {});
  }
  // The other direction: the extension is newer than the app it is talking
  // to. Without this the pair fails one door at a time (unreleased).
  if (state.api && state.api < 2) {
    OLDEXT_MODE = "app";
    $("oldext").hidden = false;
    $("found").hidden = true;
    $("empty").hidden = true;
    $("pagedoor").hidden = true;
    hidePageLinks();
    renderOldExt(state);
    return;
  }
  const mine = (api.runtime.getManifest && api.runtime.getManifest().version) || "";
  if (state.minExtension && versionLess(mine, state.minExtension)) {
    // The app has moved on and this build does not speak its language: say so
    // instead of failing one door at a time (unreleased).
    OLDEXT_MODE = "ext";
    $("oldext").hidden = false;
    $("found").hidden = true;
    $("empty").hidden = true;
    $("pagedoor").hidden = true;
    hidePageLinks();
    renderOldExt(state);
    return;
  }
  if (state.hasToken === false) {
    // No token: every door ends in 401. Say it before a person downloads and
    // then wonders why the app refused (unreleased).
    $("token").hidden = false;
    $("found").hidden = true;
    $("empty").hidden = true;
    $("pagedoor").hidden = true;
    hidePageLinks();
    const open = $("tokenOpts");
    if (open) open.onclick = () => api.runtime.openOptionsPage();
    return;
  }
  ENGINE_BASE = String(state.url || "").replace(/\/$/, "");
  if (isNonWebTab(tab)) {
    $("found").hidden = true;
    $("empty").hidden = false;
    $("pagedoor").hidden = true;
    hidePageLinks();
    renderEmptyState();
    api.runtime.sendMessage({ type: "recentJobs" })
      .then((recRes) => { if (recRes) renderRecent(recRes); })
      .catch(() => {});
    return;
  }
  const [recRes, mediaRes] = await Promise.all([
    api.runtime.sendMessage({ type: "recentJobs" }).catch(() => null),
    api.runtime.sendMessage({ type: "getMedia", tabId: tab.id }),
  ]);
  if (recRes) {
    try { renderRecent(recRes); } catch (_) { /* nothing to mirror */ }
  }
  const res = mediaRes;
  ITEMS = (res && res.items) || [];
  POSTER = (res && res.poster) || "";
  MSE = !!(res && res.mse);
  // Paint immediately from URL-derived labels; skip rank/shape on empty tabs.
  render();
  if (ITEMS.length > 0) {
    const rankP = Promise.resolve(api.runtime.sendMessage({ type: "rank", items: ITEMS }))
      .then((nextRank) => {
        if (!SENT && nextRank) {
          RANK = nextRank;
          render();
        }
      })
      .catch(() => {});
    const shapeP = new Promise((resolve) => {
      const timer = setTimeout(() => resolve(null), 2500);
      if (timer && timer.unref) timer.unref();
      Promise.resolve(api.runtime.sendMessage({ type: "shape", items: ITEMS, tabId: (TAB || {}).id }))
        .then((val) => { clearTimeout(timer); resolve(val); })
        .catch(() => { clearTimeout(timer); resolve(null); });
    })
      .then((nextShape) => {
        if (!SENT && nextShape) {
          SHAPE = nextShape;
          render();
        }
      })
      .catch(() => {});
    // Keep page-door and page-links moving without waiting on a slow CDN shape probe.
    await Promise.all([
      togglePageDoor(),
      loadPageLinks(tab),
    ]);
    await Promise.all([rankP, shapeP]);
  } else {
    await Promise.all([
      togglePageDoor(),
      loadPageLinks(tab),
    ]);
  }
})();
