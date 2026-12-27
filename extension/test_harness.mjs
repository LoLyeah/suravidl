// The extension's background logic, run for real in Node with a stubbed chrome
// API. The emulator can host the Android shell but not a Chrome extension, and
// a browser test would drag xvfb into CI — so the listeners are fired here with
// realistic requests and everything they do is asserted: what gets remembered,
// what gets captured, and what the engine is asked.
//
// Run: node extension/test_harness.mjs   (exit 1 with a list of failures)
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";

const here = dirname(fileURLToPath(import.meta.url));
const src = readFileSync(join(here, "background.js"), "utf8");
const i18nSrc = readFileSync(join(here, "i18n.js"), "utf8");
const popupSrc = readFileSync(join(here, "popup.js"), "utf8");
const popupFull = i18nSrc + "\n" + popupSrc;   // the extension's own t() rides along

const failures = [];
const ok = (cond, what) => {
  if (!cond) failures.push(what);
};

// Node 21+ exposes globalThis.navigator as a getter-only accessor, so a plain
// assignment throws in strict-mode modules. Define it as a configurable data
// property while a test stubs navigator.language, and restore it the same way.
const setNavigator = (value) => {
  Object.defineProperty(globalThis, "navigator", {
    value, configurable: true, writable: true,
  });
};

// -- a chrome stub with just enough surface ---------------------------------
const listeners = { beforeRequest: [], beforeSendHeaders: [], headersReceived: [],
                    beforeRedirect: [], beforeSendHeadersSpec: null, menuClicks: [] };
const menusMade = [];
const store = {};
const badge = {};
const fetchCalls = [];
const headCalls = [];
let onRemoved = [];
let onUpdated = [];
let onMessage = null;

globalThis.chrome = {
  action: { setBadgeText: ({ tabId, text }) => (badge[tabId] = text) },
  contextMenus: {
    create: (props, cb) => { menusMade.push(props); if (cb) cb(); },
    removeAll: (cb) => { if (cb) cb(); },
    onClicked: { addListener: (fn) => listeners.menuClicks.push(fn) },
  },
  storage: {
    local: {
      get(defaults, cb) {
        const read = () => {
          const out = { ...defaults };
          for (const k of Object.keys(defaults)) if (k in store) out[k] = store[k];
          return out;
        };
        // the real API takes a callback *or* returns a promise — both forms are
        // used in background.js, so both must work here
        if (typeof cb === "function") {
          Promise.resolve().then(() => cb(read()));
          return undefined;
        }
        return Promise.resolve().then(read);
      },
      set(obj, cb) {
        Object.assign(store, JSON.parse(JSON.stringify(obj)));
        if (cb) Promise.resolve().then(cb);
      },
    },
  },
  webRequest: {
    // Chrome exposes the extraHeaders constant; Firefox's object does not —
    // that difference is what the guard in background.js reads (see the
    // Firefox section below)
    OnBeforeSendHeadersOptions: { EXTRA_HEADERS: "extraHeaders" },
    onBeforeRequest: { addListener: (fn) => listeners.beforeRequest.push(fn) },
    onBeforeSendHeaders: {
      addListener: (fn, _filter, spec) => {
        listeners.beforeSendHeadersSpec = spec;
        listeners.beforeSendHeaders.push(fn);
      },
    },
    onHeadersReceived: { addListener: (fn) => listeners.headersReceived.push(fn) },
    onBeforeRedirect: { addListener: (fn) => listeners.beforeRedirect.push(fn) },
  },
  tabs: {
    onRemoved: { addListener: (fn) => onRemoved.push(fn) },
    onUpdated: { addListener: (fn) => onUpdated.push(fn) },
    query() {},
  },
  runtime: {
    onMessage: { addListener: (fn) => (onMessage = fn) },
    getManifest: () => ({ version: "0.5.33" }),
  },
  };

globalThis.fetch = async (url, opts = {}) => {
  fetchCalls.push({ url, opts });
  // the true-size probe (v0.5.21): this one address answers a HEAD with the
  // real length, so a sliced find can learn it without downloading a byte
  if (/^HEAD$/i.test(opts.method || "") && url === "https://cdn.fb/probe.mp4?oh=1") {
    headCalls.push(url);
    return { ok: true, status: 200, headers: {
      get: (n) => (/^content-length$/i.test(n) ? "5242880" : null),
    } };
  }
  // a CDN that refuses HEAD still answers a one-byte range with the total in
  // Content-Range (v0.5.21)
  if (url === "https://cdn.fb/ranged.mp4?oh=9") {
    if (/^HEAD$/i.test(opts.method || "")) {
      return { ok: false, status: 403, text: async () => "no" };
    }
    if (/bytes=0-0/.test(String((opts.headers || {}).Range || ""))) {
      return { ok: false, status: 206, headers: {
        get: (n) => (/^content-range$/i.test(n) ? "bytes 0-0/7340032" : null),
      } };
    }
  }
  if (/reddit\.com\/.*\/s\//i.test(url)) {
    // the follow-redirect resolve: Chrome exempts extension fetches that
    // hold host permissions, so the canonical address comes back
    return { ok: true, status: 200,
             url: "https://www.reddit.com/r/y/comments/zzz9/followed/",
             json: async () => ({}) };
  }
  if (url.endsWith("/jobs")) {
    if ((opts.method || "GET") === "GET") {
      return { ok: true, status: 200, json: async () => ({ jobs: [
        { id: "m2", title: "reddit video", status: "completed",
          created_at: "2026-10-10T02:00:00Z",
          note: "the thumbnail could not be embedded" },
        { id: "m1", title: "clip", status: "downloading",
          created_at: "2026-10-10T01:00:00Z" },
      ] }) };
    }
    return { ok: true, status: 200, json: async () => ({ id: "J9" }) };
  }
  if (url.endsWith("/sniff/patterns")) {
    // an extension the baked-in fallback does not know: proof the engine's list
    // is what is in use
    return { ok: true, json: async () => ({ ext: ["mp4", "m3u8", "ts", "xyz"] }) };
  }
  if (url.endsWith("/sniff/rank")) {
    return {
      ok: true,
      json: async () => ({
        items: [{ url: "https://cdn/x.m3u8", kind: "manifest", hidden: false, reason: "" }],
        hidden: 0,
      }),
    };
  }
  if (url.endsWith("/health")) {
    return { ok: true, status: 200, json: async () => ({ ok: true, version: "0.39.2" }) };
  }
  if (url.endsWith("/handoff")) {
    return { ok: true, status: 200,
             json: async () => ({ ok: true, id: "hm1", status: "probing" }) };
  }
  if (url.endsWith("/jobs/batch")) {
    const list = (JSON.parse(opts.body || "{}").urls) || [];
    return { ok: true, status: 200,
             json: async () => ({ jobs: list.map((_, i) => ({ id: "B" + i })), skipped: [] }) };
  }
  if (url.endsWith("/match")) {
    const urls = (JSON.parse(opts.body || "{}").urls) || [];
    return { ok: true, status: 200, json: async () => ({
      matches: urls.map((u) => ({ url: u, extractor: null })),
    }) };
  }
  return { ok: false, status: 404, text: async () => "nope" };
};

// -- load the extension source as a plain script -----------------------------
// Loading twice is also how a worker restart is simulated: MV3 workers are
// ephemeral, so `new Function(src)()` against the same storage is exactly what
// Chrome does when it wakes the worker up again.
function load() {
  new Function(src)();
}
load();

const settle = () => new Promise((r) => setTimeout(r, 25));
const req = (type, url, extra = {}) => ({ tabId: 7, type, url, ...extra });
const sent = [
  { name: "Cookie", value: "sid=1" },
  { name: "User-Agent", value: "UA/1" },
  { name: "Referer", value: "https://site/watch" },
  { name: "Accept-Language", value: "en" },
  { name: "Authorization", value: "Bearer nope" },
];
const found = () => ((store.tabMedia || {})[7] || []).map((m) => m.url);

// 1. what counts as a find — and, just as important, what does not
listeners.beforeRequest[0](req("media", "https://cdn/show"));
listeners.beforeRequest[0](req("image", "https://cdn/logo.png"));
listeners.beforeSendHeaders[0](req("media", "https://cdn/show", { requestHeaders: sent }));
listeners.beforeSendHeaders[0](req("image", "https://cdn/logo.png", { requestHeaders: sent }));
listeners.headersReceived[0](req("media", "https://cdn/lying", {
  responseHeaders: [{ name: "Content-Type", value: "video/mp4" }],
}));
listeners.headersReceived[0](req("media", "https://cdn/page", {
  responseHeaders: [{ name: "Content-Type", value: "text/html" }],
}));
await settle();

ok(found().includes("https://cdn/show"), "a media element request is remembered");
ok(!found().includes("https://cdn/logo.png"), "an image is not a find");
ok(found().includes("https://cdn/lying"),
   "a video/* response whose URL says nothing is a find");
ok(!found().includes("https://cdn/page"), "an HTML response is not a find");
ok(Number(badge[7]) === found().length && Number(badge[7]) >= 2,
   "the badge counts the finds");

const cap = (store.reqHeaders || {})["https://cdn/show"];
ok(cap && cap.headers.cookie === "sid=1" && cap.headers["user-agent"] === "UA/1" &&
   cap.headers.referer === "https://site/watch",
   "the handoff headers are captured: cookie, UA, referer");
ok(cap && !("accept-language" in cap.headers) && !("authorization" in cap.headers),
   "and nothing beyond what the engine forwards");
ok(!(store.reqHeaders || {})["https://cdn/logo.png"],
   "ordinary browsing's headers never reach storage");
ok(Array.isArray(listeners.beforeSendHeadersSpec) &&
   listeners.beforeSendHeadersSpec.includes("extraHeaders"),
   "chrome: the header listener asks for extraHeaders (Cookie/Referer)");

// three finds in the same tick — a player asking for its manifest and its first
// fragments together. None may be lost to a read-modify-write race.
listeners.beforeRequest[0](req("media", "https://cdn/one.ts"));
listeners.beforeRequest[0](req("media", "https://cdn/two.ts"));
listeners.beforeRequest[0](req("media", "https://cdn/three.ts"));
await settle();
ok(["one.ts", "two.ts", "three.ts"].every((n) => found().includes("https://cdn/" + n)),
   "three finds in the same tick all survive");
ok(Number(badge[7]) === found().length && Number(badge[7]) >= 5,
   "the badge follows every find");

// 1b. the response teaches a find its size (v0.5.20): the range's total when
// the player asked for a slice — never the slice's own length.
listeners.headersReceived[0](req("media", "https://cdn/sized.mp4", {
  responseHeaders: [
    { name: "Content-Type", value: "video/mp4; charset=binary" },
    { name: "Content-Length", value: "65536" },
    { name: "Content-Range", value: "bytes 0-65535/9437184" },
  ],
}));
await settle();
let sized = ((store.tabMedia || {})[7] || []).find((m) => m.url === "https://cdn/sized.mp4");
ok(sized && sized.bytes === 9437184 && sized.mime === "video/mp4",
   "a 206's range total becomes the find's size and type");
listeners.headersReceived[0](req("media", "https://cdn/sized.mp4", {
  responseHeaders: [{ name: "Content-Range", value: "bytes 0-1023/65536" }],
}));
await settle();
sized = ((store.tabMedia || {})[7] || []).find((m) => m.url === "https://cdn/sized.mp4");
ok(sized && sized.bytes === 9437184,
   "a later, smaller range does not shrink a known size");
const gotSized = await new Promise((resolve) => {
  onMessage({ type: "getMedia", tabId: 7 }, {}, resolve);
});
ok(gotSized && gotSized.items.some((i) => i.url === "https://cdn/sized.mp4" &&
   i.bytes === 9437184 && i.mime === "video/mp4"),
   "the popup is told the size and the type");
listeners.headersReceived[0](req("media", "https://cdn/sized.mp4", {
  responseHeaders: [{ name: "Content-Length", value: "12" }],
}));
await settle();

// 1c. the same file fetched in byte slices (Facebook's reel player): one
// signed address with bytestart/byteend per range is ONE find, never twenty,
// and a slice's own length is never mistaken for the file's size (v0.5.21).
const fbBase = "https://cdn.fb/collapse.mp4?oh=11&oe=22&__gda__=33";
const fbSlice = (from, to) => fbBase + "&bytestart=" + from + "&byteend=" + to;
const fbHeaders = [
  { name: "Content-Type", value: "video/mp4" },
  { name: "Content-Length", value: "18431" },
];
const fbFinds = () => ((store.tabMedia || {})[7] || []).filter((m) => m.url === fbBase);
listeners.headersReceived[0](req("media", fbSlice(0, 18431), { responseHeaders: fbHeaders }));
await settle();
listeners.headersReceived[0](req("media", fbSlice(18432, 36863), { responseHeaders: fbHeaders }));
await settle();
ok(fbFinds().length === 1, "the slices of one file collapse to one find");
ok(fbFinds()[0] && fbFinds()[0].url.indexOf("bytestart") === -1 &&
   fbFinds()[0].url.indexOf("byteend") === -1,
   "…keyed by the signed address without the slice params");
ok(fbFinds()[0] && fbFinds()[0].bytes === 0,
   "…and 18431 is not taken for the file's size");
ok(fbFinds()[0] && fbFinds()[0].alt === fbSlice(0, 18431),
   "…with the first slice kept as the engine's fallback");
listeners.beforeRequest[0](req("media", fbSlice(36864, 55295)));
await settle();
ok(fbFinds().length === 1, "a third slice does not add a second find");

// the signature is over the query as the page sent it: cutting the two range
// params must not re-encode anything else (a value's "=" would become %3D and
// the CDN would answer 403 to its own address) (v0.5.21)
const signed = "https://cdn.fb/signed.mp4?efg=eyJhIjoiYiJ9==&_nc_oc=Adm:ab,cd" +
               "&bytestart=0&byteend=99";
listeners.headersReceived[0](req("media", signed, {
  responseHeaders: [{ name: "Content-Type", value: "video/mp4" },
                    { name: "Content-Length", value: "100" }],
}));
await settle();
const signedFind = ((store.tabMedia || {})[7] || [])
  .find((m) => m.url.indexOf("signed.mp4") !== -1);
ok(signedFind && signedFind.url ===
   "https://cdn.fb/signed.mp4?efg=eyJhIjoiYiJ9==&_nc_oc=Adm:ab,cd",
   "…and every other byte of the signed query is left alone");

// 1d. the true size is asked for once per address: a HEAD when the CDN
// answers one, and never again on the next slice (v0.5.21).
const probeUrl = "https://cdn.fb/probe.mp4?oh=1";
listeners.beforeRequest[0](req("media", probeUrl + "&bytestart=0&byteend=1023"));
listeners.headersReceived[0](req("media", probeUrl + "&bytestart=0&byteend=1023", {
  responseHeaders: [{ name: "Content-Type", value: "video/mp4" },
                    { name: "Content-Length", value: "1024" }],
}));
await settle();
await settle();
const probed = () => ((store.tabMedia || {})[7] || []).find((m) => m.url === probeUrl);
ok(probed() && probed().bytes === 5242880,
   "the probe learns the file's true size from the CDN");
ok(headCalls.length === 1, "…and the address is probed once, not per slice");
listeners.beforeRequest[0](req("media", probeUrl + "&bytestart=2048&byteend=4095"));
listeners.headersReceived[0](req("media", probeUrl + "&bytestart=2048&byteend=4095", {
  responseHeaders: [{ name: "Content-Type", value: "video/mp4" },
                    { name: "Content-Length", value: "2048" }],
}));
await settle();
await settle();
ok(headCalls.length === 1, "a later slice of the same file does not re-probe");
ok(probed() && probed().bytes === 5242880,
   "…and the known size never shrinks back to a slice");

// a CDN that will not answer HEAD is asked for one byte instead: the total in
// Content-Range is the same answer (v0.5.21)
const rangedUrl = "https://cdn.fb/ranged.mp4?oh=9";
listeners.beforeRequest[0](req("media", rangedUrl + "&bytestart=0&byteend=1023"));
await settle();
await settle();
const ranged = ((store.tabMedia || {})[7] || []).find((m) => m.url === rangedUrl);
ok(ranged && ranged.bytes === 7340032,
   "a refused HEAD falls back to the range total");

// 1e. an audio-only track is served as video/mp4 and says so only in `efg`:
// the find must be labelled audio, or the row offers silence as the video
// (v0.5.21).
const efgTag = Buffer.from(JSON.stringify({ vencode_tag: "dash_ln_heaac_vbr3_audio" }))
  .toString("base64url");
const efgUrl = "https://cdn.fb/track.m4a?efg=" + efgTag;
listeners.headersReceived[0](req("media", efgUrl + "&bytestart=0&byteend=9999", {
  responseHeaders: [{ name: "Content-Type", value: "video/mp4" },
                    { name: "Content-Length", value: "10000" }],
}));
await settle();
const track = ((store.tabMedia || {})[7] || []).find((m) => m.url === efgUrl);
ok(track && track.mime === "audio/mp4",
   "an efg audio tag labels the find audio/mp4, not video/mp4");
const gotAlt = await new Promise((resolve) => {
  onMessage({ type: "getMedia", tabId: 7 }, {}, resolve);
});
const fbItem = gotAlt && gotAlt.items.find((i) => i.url === fbBase);
ok(fbItem && fbItem.alt === fbSlice(0, 18431),
   "getMedia hands the popup the slice fallback with the find");
ok(gotAlt && gotAlt.items.every((i) => typeof i.alt === "string"),
   "…and every item says alt, empty when it has none");

// 1g. the parent asset id rides with the find: a reel's picture and sound can
// be served from different edge hosts, and this is what keeps them one video
// (v0.5.28)
const assetUrl = "https://cdn.fb/asset.m4a?efg=" + Buffer.from(
  JSON.stringify({ xpv_asset_id: 4242, vencode_tag: "dash" })).toString("base64url");
listeners.beforeRequest[0](req("media", assetUrl));
await settle();
const gotAsset = await new Promise((resolve) => {
  onMessage({ type: "getMedia", tabId: 7 }, {}, resolve);
});
ok(gotAsset && gotAsset.items.some((i) => i.url === assetUrl && i.asset === "4242"),
   "the asset id in efg reaches the popup with the find");

// 1i. a VOD's chunks do not evict its manifest (v0.5.32). Sixty segments
// used to fill the ring, push the playlist out, and leave the popup showing
// fragments with no stream — Carbon named it as the highest-leverage defect.
{
  store.tabMedia = {};        // this page starts empty, whatever ran before
  store.tabManifests = {};
  const vod = "https://cdn.vod/hls/abc";
  listeners.beforeRequest[0](req("media", vod + "/master.m3u8"));
  await settle();
  for (let i = 0; i < 80; i++) {
    listeners.beforeRequest[0](req("media", vod + "/seg-" + i + ".m4s"));
  }
  await settle();
  const gotVod = await new Promise((resolve) => {
    onMessage({ type: "getMedia", tabId: 7 }, {}, resolve);
  });
  const vodItems = gotVod.items;
  ok(vodItems.some((i) => i.url === vod + "/master.m3u8"),
     "the manifest survives eighty segments");
  const families = vodItems.filter((i) => i.parts > 0);
  ok(families.length === 1 && families[0].parts === 80,
     "…and the eighty parts are one row");
  ok(vodItems.length <= 4, "…so the list stays a list, not a wall");
  ok(!vodItems.some((i) => /seg-\d+\.m4s$/.test(i.url) && i.url !== families[0].url),
     "…with no stray fragment rows beside it");
}

// 1h. an MSE marker lands per tab and reaches the popup (v0.5.31): a player
// fed by JavaScript leaves no file on the wire, and the popup must say so
onMessage({ type: "pageMse" }, { tab: { id: 7 } }, () => {});
await settle();
const gotMse = await new Promise((resolve) => {
  onMessage({ type: "getMedia", tabId: 7 }, {}, resolve);
});
ok(gotMse && gotMse.mse === true, "the tab remembers its player is fed by JavaScript");
const gotNoMse = await new Promise((resolve) => {
  onMessage({ type: "getMedia", tabId: 19 }, {}, resolve);
});
ok(gotNoMse && gotNoMse.mse === false, "…and another tab is not tarred with it");

// 1f. a scroll leaves old videos behind: a find past the window is dropped
// when the next one arrives, so the list is the last few minutes, not the
// session (v0.5.23)
store.tabMedia = { 19: [
  { url: "https://cdn/stale.mp4", foundAt: Date.now() - 25 * 60 * 1000,
    via: "network", mime: "video/mp4", bytes: 1024 },
] };
listeners.beforeRequest[0]({ tabId: 19, type: "media", url: "https://cdn/fresh.mp4" });
await settle();
const nineteen = ((store.tabMedia || {})[19] || []).map((m) => m.url);
ok(!nineteen.includes("https://cdn/stale.mp4") && nineteen.includes("https://cdn/fresh.mp4"),
   "a find older than the window does not survive the next one");
delete store.tabMedia[19];

// 2. the pattern list is the engine's
ok(fetchCalls.some((c) => c.url.endsWith("/sniff/patterns")),
   "the engine's pattern list is fetched at start");
await settle();
listeners.beforeRequest[0](req("xmlhttprequest", "https://cdn/thing.xyz?t=1"));
await settle();
ok(found().includes("https://cdn/thing.xyz?t=1"),
   "after the fetch, an extension the fallback does not know (.xyz) is a find");

// 3. ranking: the popup asks the engine and gets its answer back
const ranked = await new Promise((resolve) => {
  const keep = onMessage({ type: "rank", items: [{ url: "https://cdn/x.m3u8" }] }, {}, resolve);
  ok(keep === true, "the message handler answers asynchronously");
});
const rankCall = fetchCalls.find((c) => c.url.endsWith("/sniff/rank"));
ok(rankCall && rankCall.opts.method === "POST", "rank is a POST to /sniff/rank");
ok(rankCall && JSON.parse(rankCall.opts.body).urls[0] === "https://cdn/x.m3u8",
   "with the finds' URLs");
ok(rankCall && String(rankCall.opts.headers.Authorization).startsWith("Bearer"),
   "and the engine token");
ok(ranked && ranked.items && ranked.items[0].kind === "manifest",
   "the engine's answer reaches the popup");

// 4. a restart must not lose the engine's list: the day-long cache timer must
// not outlive the regex it cached (MV3 workers die constantly)
store.patterns = ["mp4", "m3u8", "ts", "xyz"];
store.patternsAt = Date.now();          // fresh — so no re-fetch is due
fetchCalls.length = 0;
listeners.beforeRequest.length = 0;
listeners.beforeSendHeaders.length = 0;
listeners.headersReceived.length = 0;
onRemoved = [];
onUpdated = [];
load();                                  // a fresh service-worker generation
await settle();
ok(!fetchCalls.some((c) => c.url.endsWith("/sniff/patterns")),
   "a restarted worker does not re-fetch a fresh pattern list");
listeners.beforeRequest[0](req("xmlhttprequest", "https://cdn/after-restart.xyz"));
await settle();
ok(found().includes("https://cdn/after-restart.xyz"),
   "…and still knows the engine's extensions after the restart");

// 5. headers for a URL only its *response* proves is media: held in memory,
// committed on proof — a guarded stream 403s without them
listeners.beforeSendHeaders[0](req("xmlhttprequest", "https://cdn/liar",
  { requestHeaders: sent }));
ok(!(store.reqHeaders || {})["https://cdn/liar"],
   "nothing is stored before the response proves it is media");
listeners.headersReceived[0](req("xmlhttprequest", "https://cdn/liar", {
  responseHeaders: [{ name: "Content-Type", value: "video/mp4" }],
}));
await settle();
const liar = (store.reqHeaders || {})["https://cdn/liar"];
ok(liar && liar.headers.cookie === "sid=1",
   "the held headers are committed once the response is media");
listeners.beforeSendHeaders[0](req("xmlhttprequest", "https://cdn/json",
  { requestHeaders: sent }));
listeners.headersReceived[0](req("xmlhttprequest", "https://cdn/json", {
  responseHeaders: [{ name: "Content-Type", value: "application/json" }],
}));
await settle();
ok(!(store.reqHeaders || {})["https://cdn/json"],
   "and a non-media response leaves nothing behind");

// 6. closing a tab must not resurrect its finds, nor wipe another tab's
const tab8 = { tabId: 8, type: "media", url: "https://cdn/tab8" };
listeners.beforeRequest[0](tab8);
await settle();
onRemoved[0](7);
await settle();
ok(found().length === 0, "a closed tab's finds are gone");
ok(((store.tabMedia || {})[8] || []).some((m) => m.url === "https://cdn/tab8"),
   "another tab's finds survive it");

// 7. walking the same tab to a new page empties the old list: finds belong to
// the page that asked for them. Reported live (2026-10-02): a tab moved from
// one video to the next, and the chooser still offered the old streams.
listeners.beforeRequest[0]({ tabId: 9, type: "media", url: "https://cdn/old-page" });
await settle();
ok(((store.tabMedia || {})[9] || []).length === 1, "a page's find is kept");
onUpdated[0](9, { status: "loading" });            // same page reloading
await settle();
ok(((store.tabMedia || {})[9] || []).length === 1,
   "a status-only update (the same page reloading) keeps the list");
onUpdated[0](9, { url: "https://newsite/watch?v=next" });
await settle();
ok(((store.tabMedia || {})[9] || []).length === 0, "navigating a tab empties its finds");
ok((badge[9] || "") === "", "…and clears the tab badge with it");
listeners.beforeRequest[0]({ tabId: 9, type: "media", url: "https://cdn/new-page" });
await settle();
ok(((store.tabMedia || {})[9] || []).map((m) => m.url).join() === "https://cdn/new-page",
   "…and the new page collects its own");
ok(badge[9] === "1", "…with a fresh count on the badge");

// 5. right-click → Download with suravidl (v0.40.7): the menu exists after a
// worker restart, and the deepest thing under the cursor is what gets handed
// over — a video element beats its wrapping link beats the page
ok(menusMade.some((m) => m.id === "suravidl-download"
   && (m.contexts || []).includes("video") && (m.contexts || []).includes("link")
   && (m.contexts || []).includes("audio") && (m.contexts || []).includes("page")),
   "the context menu is installed for links, video, audio, and pages");
ok(listeners.menuClicks.length >= 1, "…with its click listened for");
const clickMenu = (info, tab) =>
  listeners.menuClicks[listeners.menuClicks.length - 1](info, tab);
fetchCalls.length = 0;
await clickMenu({ srcUrl: "https://cdn/vid.mp4", linkUrl: "https://site/wrap",
                  pageUrl: "https://site/p" }, { url: "https://site/p" });
let mCall = fetchCalls.filter((c) => c.url.endsWith("/handoff")).pop();
ok(mCall && JSON.parse(mCall.opts.body).url === "https://cdn/vid.mp4",
   "a video right-click hands over the video itself");
ok(mCall && JSON.parse(mCall.opts.body).tab_url === "https://site/p",
   "…with the page as its tab");
fetchCalls.length = 0;
await clickMenu({ linkUrl: "https://cdn/linked.m3u8", pageUrl: "https://site/p" },
                { url: "https://site/p" });
mCall = fetchCalls.filter((c) => c.url.endsWith("/handoff")).pop();
ok(mCall && JSON.parse(mCall.opts.body).url === "https://cdn/linked.m3u8",
   "a link right-click hands over the link");
fetchCalls.length = 0;
await clickMenu({ pageUrl: "https://site/watch" }, { url: "https://site/watch" });
mCall = fetchCalls.filter((c) => c.url.endsWith("/handoff")).pop();
ok(mCall && JSON.parse(mCall.opts.body).url === "https://site/watch",
   "a page right-click hands over the page's own address");

// — v0.5.12: a reddit-style share link resolves before it is sent. The
// browser itself saw the redirect when the user opened the link; the next
// send of that same link uses the canonical address, never the /s/ trap —
listeners.beforeRedirect[0]({
  url: "https://www.reddit.com/r/x/s/AbC123",
  redirectUrl: "https://www.reddit.com/r/x/comments/abc123/the_thread/",
});
await settle();
fetchCalls.length = 0;
await clickMenu({ linkUrl: "https://www.reddit.com/r/x/s/AbC123", pageUrl: "https://site/p" },
                { url: "https://site/p" });
mCall = fetchCalls.filter((c) => c.url.endsWith("/handoff")).pop();
ok(mCall && JSON.parse(mCall.opts.body).url ===
   "https://www.reddit.com/r/x/comments/abc123/the_thread/",
   "a share link is handed over resolved, not as the /s/ trap");

// …and a share link the browser never visited resolves through the fetch
// (Chrome exempts extension fetches holding host permissions)
const fresh = await new Promise((resolve) => {
  const keep = onMessage({ type: "sendToEngine",
                           url: "https://www.reddit.com/r/y/s/Zz9" }, {}, resolve);
  ok(keep === true, "sendToEngine answers asynchronously");
});
ok(!!fresh, "sendToEngine completes for a share link");
const sCall = fetchCalls.filter((c) => c.url.endsWith("/jobs")).pop();
ok(sCall && JSON.parse(sCall.opts.body).url ===
   "https://www.reddit.com/r/y/comments/zzz9/followed/",
   "…and a fresh share link rides the fetch's canonical address");

// 6. the popup's quick door for several finds (v0.40.7): one batch call to
// the engine's own batch endpoint — /jobs/batch, never N single jobs
// v0.43.2: the batch rides each find's captured headers like the single
// quick door does — seed one and watch it come through keyed by URL
store.reqHeaders = { "https://cdn/a.mp4": { headers: { Referer: "https://site/" } } };
const batched = await new Promise((resolve) => {
  const keep = onMessage({ type: "sendBatch",
                           urls: ["https://cdn/a.mp4", "https://cdn/b.mp4"] }, {}, resolve);
  ok(keep === true, "sendBatch answers asynchronously");
});
const batchCall = fetchCalls.filter((c) => c.url.endsWith("/jobs/batch")).pop();
ok(batchCall && batchCall.opts.method === "POST", "the batch is a POST to /jobs/batch");
ok(batchCall && JSON.parse(batchCall.opts.body).urls.length === 2,
   "carrying every ticked find");
ok(batchCall && String(batchCall.opts.headers.Authorization).startsWith("Bearer"),
   "…with the engine token");
const batchBody = batchCall && JSON.parse(batchCall.opts.body);
ok(batchBody && batchBody.headers_by_url &&
   batchBody.headers_by_url["https://cdn/a.mp4"].Referer === "https://site/",
   "the captured headers ride the batch, keyed by URL");
ok(batchBody && !batchBody.headers_by_url["https://cdn/b.mp4"],
   "links with nothing captured stay out of the map");
ok(batched && batched.ok && batched.queued === 2,
   "the engine's own count comes back to the popup");

// — the Firefox flavor -------------------------------------------------------
// Measured on Firefox 157 while the AMO-listed 0.5.2 build was broken:
// `chrome.*` is a callback-only shim (tabs.query / sendMessage /
// storage.local.get return undefined there without a callback — not
// promises), `browser.*` returns promises, and an `extraInfoSpec` value
// Firefox does not know is a thrown TypeError, not a no-op. That throw killed
// the shipped background script mid-load (line 146) and took the popup's
// message port with it — nothing ever worked. This section runs the same
// source against a stub shaped like the real thing, so the class cannot come
// back silently.
{
  const ff = {
    listeners: { beforeRequest: [], beforeSendHeaders: [], headersReceived: [],
                 beforeRedirect: [] },
    // a configured install is the normal case; the no-token state has its own
    // test and would otherwise turn every popup test into that plate
    spec: null, store: { engineToken: "test-token" }, badge: {}, fetchCalls: [],
    onRemoved: [], onUpdated: [], onMessage: null,
    jobsStatus: 200, handoffStatus: 200, healthOk: true, enginePort: 0,
    minExtension: "0.5.24",
    batchStatus: 200, batchSkipped: false, jobsList: null, jobsListStatus: 200,
  };
  const clone = (o) => JSON.parse(JSON.stringify(o));
  const readStore = (defaults) => {
    const out = { ...defaults };
    for (const k of Object.keys(defaults)) if (k in ff.store) out[k] = ff.store[k];
    return out;
  };
  const sendToBg = (msg) => new Promise((resolve) => {
    if (!ff.onMessage) return resolve(undefined);
    const keep = ff.onMessage(msg, {}, resolve);
    if (!keep) resolve(undefined);
  });

  // the callback-only namespace
  const chromeStub = {
    action: { setBadgeText: ({ tabId, text }) => (ff.badge[tabId] = text) },
    storage: { local: {
      get(defaults, cb) {
        if (typeof cb !== "function") return undefined;   // measured: no promise
        Promise.resolve().then(() => cb(readStore(defaults)));
      },
      set(obj, cb) {
        Object.assign(ff.store, clone(obj));              // measured: the write happens
        if (typeof cb === "function") Promise.resolve().then(cb);
      },
    } },
    webRequest: {
      OnBeforeSendHeadersOptions: { REQUESTHEADERS: "requestHeaders", BLOCKING: "blocking" },
      onBeforeRequest: { addListener: (fn) => ff.listeners.beforeRequest.push(fn) },
      onBeforeSendHeaders: {
        addListener: (fn, _filter, spec) => {
          for (const s of spec || []) {
            if (s !== "requestHeaders" && s !== "blocking") {
              throw new Error('Type error for parameter extraInfoSpec (Invalid enumeration value "' + s + '")');
            }
          }
          ff.spec = spec;
          ff.listeners.beforeSendHeaders.push(fn);
        },
      },
      onHeadersReceived: { addListener: (fn) => ff.listeners.headersReceived.push(fn) },
      onBeforeRedirect: { addListener: (fn) => ff.listeners.beforeRedirect.push(fn) },
    },
    tabs: {
      onRemoved: { addListener: (fn) => ff.onRemoved.push(fn) },
      onUpdated: { addListener: (fn) => ff.onUpdated.push(fn) },
      query(_q, cb) {
        if (typeof cb === "function") {
          Promise.resolve().then(() => cb([{ id: 7, url: ff.tabUrl || "https://example.com/" }]));
        }
        return undefined;                                  // measured: no promise
      },
      sendMessage(_tabId, msg, cb) {
        const ans = (msg && msg.type === "pageLinks")
          ? { links: ff.pageLinks || [] } : {};
        if (typeof cb === "function") Promise.resolve().then(() => cb(ans));
        return undefined;
      },
    },
    runtime: {
      onMessage: { addListener: (fn) => (ff.onMessage = fn) },
      sendMessage(_m, cb) {
        if (typeof cb === "function") Promise.resolve().then(() => cb({}));
        return undefined;                                  // measured: no promise
      },
      openOptionsPage() {},
    },
  };
  // the promise namespace — Firefox's canonical menus live here, NOT on
  // chrome.* (measured: chrome.contextMenus is not a Firefox alias)
  const ffMenus = { made: [], clicks: [] };
  const browserStub = {
    storage: { local: {
      get: (defaults) => Promise.resolve(readStore(defaults)),
      set: (obj) => { Object.assign(ff.store, clone(obj)); return Promise.resolve(); },
    } },
    tabs: {
      query: () => Promise.resolve([{ id: 7, url: ff.tabUrl || "https://example.com/" }]),
      sendMessage: (_tabId, msg) => Promise.resolve(
        (msg && msg.type === "pageLinks") ? { links: ff.pageLinks || [] } : {}
      ),
    },
    runtime: { sendMessage: sendToBg, openOptionsPage() {},
               getManifest: () => ({ version: "0.5.33" }) },
    menus: {
      create: (props, cb) => { ffMenus.made.push(props); if (cb) cb(); return Promise.resolve(); },
      removeAll: (cb) => { if (cb) cb(); return Promise.resolve(); },
      onClicked: { addListener: (fn) => ffMenus.clicks.push(fn) },
    },
  };

  const saved = { chrome: globalThis.chrome, browser: globalThis.browser,
                  fetch: globalThis.fetch, document: globalThis.document };
  globalThis.chrome = chromeStub;
  globalThis.browser = browserStub;
  globalThis.fetch = async (url, opts = {}) => {
    ff.fetchCalls.push({ url, opts });
    if (/reddit\.com\/.*\/s\//i.test(url)) {
      // measured: Firefox background fetches are CORS-bound — a redirect
      // fetch to another origin cannot read the answer there
      throw new Error("TypeError: NetworkError when attempting to fetch resource.");
    }
    if (url.endsWith("/sniff/patterns")) {
      return { ok: true, json: async () => ({ ext: ["mp4", "m3u8", "ts"] }) };
    }
    if (url.endsWith("/sniff/rank")) {
      return { ok: true, json: async () => ({ items: [], hidden: 0 }) };
    }
    if (url.endsWith("/health")) {
      // the engine's port ladder: ff.enginePort narrows which rung answers
      const port = (/127\.0\.0\.1:(\d+)\//.exec(url) || [])[1] || "8787";
      if (ff.healthOk && (!ff.enginePort || String(ff.enginePort) === port)) {
        return { ok: true, status: 200, json: async () => ({
          ok: true, version: "0.39.2", api: ff.api || 2,
          min_extension: ff.minExtension || "0.5.24" }) };
      }
      throw new Error("connect ECONNREFUSED " + url);
    }
    if (url.endsWith("/handoff")) {
      if (ff.handoffStatus === 200) {
        return { ok: true, status: 200,
                 json: async () => ({ ok: true, id: "h1", status: "probing" }) };
      }
      return { ok: false, status: ff.handoffStatus, text: async () => '{"detail":"gone"}' };
    }
    if (url.endsWith("/jobs/batch")) {
      if (ff.batchStatus === 401) {
        return { ok: false, status: 401, text: async () => '{"detail":"unauthorized"}' };
      }
      if (ff.batchSkipped) {
        return { ok: true, status: 200,
                 json: async () => ({ jobs: [], skipped: [{ url: "u0", error: "not a link" }] }) };
      }
      const list = (JSON.parse(opts.body || "{}").urls) || [];
      return { ok: true, status: 200,
               json: async () => ({ jobs: list.map((_, i) => ({ id: "B" + i })), skipped: [] }) };
    }
    if (url.endsWith("/jobs")) {
      if ((opts.method || "GET") === "GET") {
        if (ff.jobsListStatus === 401) {
          return { ok: false, status: 401, text: async () => '{"detail":"unauthorized"}' };
        }
        return { ok: true, status: 200, json: async () => ({ jobs: ff.jobsList || [] }) };
      }
      if (ff.jobsStatus === 200) {
        return { ok: true, status: 200, json: async () => ({ id: "J7" }) };
      }
      return { ok: false, status: ff.jobsStatus, text: async () => '{"detail":"unauthorized"}' };
    }
    if (url.endsWith("/match")) {
      if (ff.matchHook) return ff.matchHook(url, opts);
      if (ff.matchFail) {
        if (ff.matchFail === "throw") throw new Error("connect ECONNREFUSED " + url);
        return { ok: false, status: Number(ff.matchFail) || 500, text: async () => "err" };
      }
      const urls = (JSON.parse(opts.body || "{}").urls) || [];
      const map = ff.matchMap || {
        "https://www.facebook.com/reel/1234567890": "facebook:reel",
        "https://www.youtube.com/watch?v=dQw4w9WgXcQ": "youtube",
      };
      return {
        ok: true, status: 200,
        json: async () => ({
          matches: urls.map((u) => ({ url: u, extractor: (u in map) ? map[u] : null })),
        }),
      };
    }
    return { ok: false, status: 404, text: async () => "nope" };
  };

  let ffLoaded = true;
  try { new Function(src)(); }
  catch (e) {
    ffLoaded = false;
    failures.push("firefox: the background script must load without throwing (" + e + ")");
  }
  if (ffLoaded) {
    ok(ff.listeners.beforeSendHeaders.length === 1,
       "firefox: the header listener registers instead of throwing");
    ok(Array.isArray(ff.spec) && !ff.spec.includes("extraHeaders"),
       "firefox: the spec never asks for a value Firefox refuses");
    ok(ff.onMessage !== null, "firefox: the popup's message port exists");

    ff.listeners.beforeRequest[0]({ tabId: 7, type: "media", url: "https://cdn/ff.mp4" });
    await settle();
    const got = await sendToBg({ type: "getMedia", tabId: 7 });
    ok(got && got.items && got.items.length === 1, "firefox: getMedia answers with the find");

    // — v0.5.13: a content-script report lands in the tab's find list with
    //   its via; a report without a real sender tab is refused —
    const pf = await new Promise((resolve) =>
      ff.onMessage({ type: "pageFind", url: "https://cdn/from-player/noext", via: "player" },
                   { tab: { id: 12 } }, resolve));
    await settle();
    ok(pf && pf.ok, "firefox: a page-side find is accepted");
    ok(((ff.store.tabMedia || {})[12] || []).some(
      (m) => m.url === "https://cdn/from-player/noext" && m.via === "player"),
      "firefox: …stored, with how it was found");
    const forged = await new Promise((resolve) =>
      ff.onMessage({ type: "pageFind", url: "https://cdn/forged" }, {}, resolve));
    await settle();
    ok(forged && forged.ok === false &&
       !Object.values(ff.store.tabMedia || {}).some(
         (l) => (l || []).some((m) => m.url === "https://cdn/forged")),
       "firefox: a report without a sender tab is refused");

    await sendToBg({ type: "rank", items: [{ url: "https://cdn/ff.mp4" }] });
    ok(ff.fetchCalls.some((c) => c.url.endsWith("/sniff/rank")),
       "firefox: rank reaches the engine through the promise namespace");

    // the popup's handoff (v0.39.0): the find plus its captured headers go to
    // /handoff, the engine probes them itself and the app opens on the format
    // list — the quality choice lives there, not in this popup
    const st = await sendToBg({ type: "engineState" });
    ok(st && st.ok && st.version === "0.39.2", "firefox: engineState reads /health");
    ff.store.reqHeaders = { "https://cdn/ff.mp4": { headers: { cookie: "sid=1" } } };
    const hand = await sendToBg({ type: "sendHandoff", url: "https://cdn/ff.mp4",
                                  urls: ["https://cdn/ff.mp4"], tabUrl: "https://site/watch" });
    ok(hand && hand.ok && hand.mode === "handoff" && hand.handoff.id === "h1",
       "firefox: sendHandoff returns the engine's handoff");
    const hCall = ff.fetchCalls.find((c) => c.url.endsWith("/handoff"));
    ok(hCall && hCall.opts.method === "POST", "firefox: …as a POST to /handoff");
    const hBody = hCall && JSON.parse(hCall.opts.body);
    ok(hBody && hBody.url === "https://cdn/ff.mp4" && hBody.tab_url === "https://site/watch",
       "firefox: the handoff carries the stream and its tab");
    ok(hBody && hBody.headers && hBody.headers.cookie === "sid=1",
       "firefox: …and the captured request headers");
    ok(String(hCall.opts.headers.Authorization).startsWith("Bearer"),
       "firefox: …with the token");

    // right-click → Download with suravidl (v0.40.7), through the promise
    // namespace — this must not depend on chrome.contextMenus existing
    ok(ffMenus.made.some((m) => m.id === "suravidl-download"),
       "firefox: the context menu installs through browser.menus");
    ff.fetchCalls.length = 0;
    await ffMenus.clicks[ffMenus.clicks.length - 1]({ srcUrl: "https://cdn/ffmenu.mp4" },
                                                    { url: "https://ffsite/p" });
    const fmCall = ff.fetchCalls.filter((c) => c.url.endsWith("/handoff")).pop();
    ok(fmCall && JSON.parse(fmCall.opts.body).url === "https://cdn/ffmenu.mp4",
       "firefox: a video right-click hands over the video");

    // the popup's quick door for several finds (v0.40.7): one batch call,
    // answered per-link; all-skipped and 401 both stay speakable
    const fB = await sendToBg({ type: "sendBatch", urls: ["u1", "u2", "u3"] });
    ok(fB && fB.ok && fB.queued === 3, "firefox: sendBatch queues every find");
    ff.batchSkipped = true;
    const fSkip = await sendToBg({ type: "sendBatch", urls: ["u1"] });
    ok(fSkip && !fSkip.ok && /skipped/.test(fSkip.error || ""),
       "firefox: a batch where every link was skipped is a failure to report");
    ff.batchSkipped = false;
    ff.batchStatus = 401;
    const fDenied = await sendToBg({ type: "sendBatch", urls: ["u1"] });
    ok(fDenied && !fDenied.ok && /token/i.test(fDenied.error || ""),
       "firefox: a 401 on the batch says the token is the problem");
    ff.batchStatus = 200;

    ff.handoffStatus = 404;
    const older = await sendToBg({ type: "sendHandoff", url: "https://cdn/ff.mp4" });
    ok(older && older.ok && older.mode === "job" && older.job.id === "J7",
       "firefox: an engine without /handoff falls back to the old one-shot job");
    ff.handoffStatus = 200;
    // the app can move down the port ladder when its preferred port was
    // busy at launch: the extension walks the same ladder instead of
    // declaring a running app dead (the reported bug)
    ff.enginePort = 8789;
    ff.fetchCalls.length = 0;
    const stPort = await sendToBg({ type: "engineState" });
    ok(stPort && stPort.ok && /:8789/.test(stPort.url || ""),
       "firefox: engineState finds the engine on a neighbouring port");
    ok(ff.store.discoveredUrl === "http://127.0.0.1:8789",
       "firefox: …and remembers where it found it");
    const hPort = await sendToBg({ type: "sendHandoff", url: "https://cdn/ff.mp4",
                                   urls: [], tabUrl: "https://site/x" });
    const hPortCall = ff.fetchCalls.filter((c) => c.url.endsWith("/handoff")).pop();
    ok(hPort && hPort.ok && hPortCall && /:8789/.test(hPortCall.url),
       "firefox: the handoff follows the discovered port");
    ff.enginePort = 0;

    ff.healthOk = false;
    ff.fetchCalls.length = 0;
    const stDown = await sendToBg({ type: "engineState" });
    ok(stDown && !stDown.ok, "firefox: a dead engine reads as not running");
    ok(ff.fetchCalls.filter((c) => c.url.endsWith("/health")).length >= 5,
       "firefox: …after actually walking the ladder, not assuming");
    ff.healthOk = true;

    ff.store.engineUrl = "http://127.0.0.1:8787";
    ff.store.engineToken = "t";
    const sent = await sendToBg({ type: "sendToEngine", url: "https://cdn/ff.mp4" });
    ok(sent && sent.ok && sent.job.id === "J7", "firefox: the handoff returns the engine's job");
    const jobCall = ff.fetchCalls.find((c) => c.url.endsWith("/jobs"));
    ok(jobCall && jobCall.opts.method === "POST", "firefox: …as a POST to /jobs");
    ok(jobCall && String(jobCall.opts.headers.Authorization).startsWith("Bearer"),
       "firefox: with the token");

    ff.jobsStatus = 401;
    const denied = await sendToBg({ type: "sendToEngine", url: "https://cdn/ff.mp4" });
    ok(denied && !denied.ok && /token/i.test(denied.error || ""),
       "firefox: a 401 says the token is the problem");

    // — v0.5.12: the share-link map resolves here too; an unmapped link
    //   passes through unchanged (Firefox's background fetches are CORS-
    //   bound, so the map — filled by the browser's own redirects — is the
    //   path, and a miss must never mangle the link) —
    ff.listeners.beforeRedirect[0]({
      url: "https://www.reddit.com/r/x/s/AbC123",
      redirectUrl: "https://www.reddit.com/r/x/comments/abc123/the_thread/",
    });
    await settle();
    const fShare = await sendToBg({ type: "sendHandoff",
      url: "https://www.reddit.com/r/x/s/AbC123", urls: [],
      tabUrl: "https://www.reddit.com/r/x/s/AbC123" });
    const fShareCall = ff.fetchCalls.filter((c) => c.url.endsWith("/handoff")).pop();
    const fShareBody = fShareCall && JSON.parse(fShareCall.opts.body);
    ok(fShare && fShare.ok && fShareBody &&
       fShareBody.url === "https://www.reddit.com/r/x/comments/abc123/the_thread/" &&
       fShareBody.tab_url === "https://www.reddit.com/r/x/comments/abc123/the_thread/",
       "firefox: a seen share redirect resolves the link and its tab");
    const fFresh = await sendToBg({ type: "sendHandoff",
      url: "https://www.reddit.com/r/never/s/Ww1", urls: [], tabUrl: "" });
    const fFreshCall = ff.fetchCalls.filter((c) => c.url.endsWith("/handoff")).pop();
    ok(fFresh && fFresh.ok &&
       JSON.parse(fFreshCall.opts.body).url === "https://www.reddit.com/r/never/s/Ww1",
       "firefox: an unmapped share link passes through unchanged, never mangled");

    // — the mirror: recentJobs answers in the lean shape, newest first, the
    //   caveat note included —
    ff.jobsList = [
      { id: "m1", title: "clip", url: "https://cdn/a.mp4", status: "downloading",
        created_at: "2026-10-10T01:00:00Z", note: "" },
      { id: "m2", title: "reddit video", url: "https://cdn/b.mp4", status: "completed",
        created_at: "2026-10-10T02:00:00Z",
        note: "the thumbnail could not be embedded" },
    ];
    const rec = await sendToBg({ type: "recentJobs" });
    ok(rec && rec.ok && rec.jobs.length === 2 && rec.jobs[0].id === "m2",
       "firefox: recentJobs sorts newest-first");
    ok(rec && rec.jobs[0].note.indexOf("thumbnail") !== -1 && !("filepath" in rec.jobs[0]),
       "firefox: …with the note, in the lean shape");

    // and the popup script itself, against that same environment (v0.39.0:
    // a doorman — plain words, a chooser only when the page offered several
    // streams, and ONE handoff; the quality pick happens in the app)
    const el = (tag = "div") => ({
      tagName: tag, hidden: false, className: "", value: "", src: "", style: {},
      checked: false, disabled: false, name: "", type: "", onclick: null, children: [],
      classList: {
        _s: new Set(),
        add(...c) { for (const x of c) this._s.add(x); },
        remove(...c) { for (const x of c) this._s.delete(x); },
        contains(c) { return this._s.has(c); },
        toggle(c, on) { on ? this._s.add(c) : this._s.delete(c); },
      },
      setAttribute(n, v) { (this._attrs = this._attrs || {})[n] = String(v); },
      getAttribute(n) { return (this._attrs || {})[n] ?? null; },
      append(...kids) { this.children.push(...kids); },
      appendChild(k) { this.children.push(k); },
      querySelector(sel) {
        const find = (el) => {
          for (const c of el.children || []) {
            if (c.tagName === "input") return c;
            const deep = find(c);
            if (deep) return deep;
          }
          return null;
        };
        return sel.includes("input") ? find(this) : null;
      },
      _text: "",
      set textContent(v) { this._text = v; if (v === "") this.children = []; },
      get textContent() { return this._text; },
    });
    const ids = ["engine", "engineText", "found", "site", "favicon", "hostline",
                 "headline", "subline", "pickgroup", "streams", "foldline", "cards",
                 "cardhint", "onevideo", "onethumb", "onemeta", "send",
                 "empty", "down", "retry", "rescan", "quick", "status",
                 "optsLink", "ver", "allbtn", "recent", "recentList",
                 "pagedoor", "pagedl", "pagelinks", "pagelinksChecking", "pagelinksList",
                 "emptyHead", "emptySub", "token", "tokenOpts",
                 "oldext", "oldextHead", "oldextSay", "oldextHint"];
    const mkNodes = () => {
      const nodes = {};
      for (const id of ids) nodes[id] = el();
      // mirrors popup.html: these start hidden and the script unhides them
      for (const id of ["found", "empty", "down", "pickgroup", "site", "favicon", "recent",
                        "cards", "cardhint", "onevideo", "pagedoor", "pagelinks",
                        "pagelinksChecking", "token", "oldext"]) {
        nodes[id].hidden = true;
      }
      return nodes;
    };
    const installDom = (nodes) => {
      globalThis.document = {
        getElementById: (id) => {
          if (!ids.includes(id)) {
            failures.push("firefox: the popup asked for an id popup.html lacks (" + id + ")");
          }
          return nodes[id] || null;
        },
        createElement: (t) => el(t),
        querySelector: (sel) => {
          const m = /#([\w-]+)\s+input/.exec(sel);
          const inputs = [];
          const collect = (el) => {
            for (const c of el.children || []) {
              if (c.tagName === "input") inputs.push(c);
              collect(c);
            }
          };
          if (m && nodes[m[1]]) collect(nodes[m[1]]);
          return sel.includes(":checked")
            ? (inputs.find((i) => i.checked) || null)
            : (inputs[0] || null);
        },
      };
      return nodes;
    };
    let optsOpened = false;
    browserStub.runtime.openOptionsPage = () => (optsOpened = true);
    ff.jobsStatus = 200;

    // — one find: the plain flow —
    let nodes = installDom(mkNodes());
    try { new Function(popupFull)(); }
    catch (e) {
      failures.push("firefox: the popup script must load without throwing (" + e + ")");
    }
    await settle();
    await settle();
    ok(nodes.found.hidden === false && nodes.down.hidden === true,
       "firefox: with the engine up, the popup shows the found card");
    ok(nodes.engine.className.includes("ok") &&
       nodes.engineText.textContent === "engine ready",
       "firefox: the engine chip says ready");
    ok(nodes.headline.textContent === "Video found on this page",
       "firefox: one find reads as one video, in plain words");
    ok(nodes.pickgroup.hidden === true, "firefox: no chooser is forced for a single stream");
    await nodes.send.onclick();
    const pCall = ff.fetchCalls.filter((c) => c.url.endsWith("/handoff")).pop();
    ok(pCall && JSON.parse(pCall.opts.body).url === "https://cdn/ff.mp4",
       "firefox: the button hands the find to the engine");
    ok(/✓ Sent — choose the quality in suravidl\./.test(nodes.status.textContent),
       "firefox: and says where the quality gets chosen");
    ok(nodes.send.disabled === true, "firefox: the handoff cannot be sent twice");

    // — the other door: quick download takes the best quality right away —
    nodes = installDom(mkNodes());
    try { new Function(popupFull)(); }
    catch (e) {
      failures.push("firefox: the popup reload must load without throwing (" + e + ")");
    }
    await settle();
    await settle();
    await nodes.quick.onclick();
    const qCall = ff.fetchCalls.filter((c) => c.url.endsWith("/jobs")).pop();
    const qBody = qCall && JSON.parse(qCall.opts.body);
    ok(qBody && qBody.url === "https://cdn/ff.mp4" && qBody.headers.cookie === "sid=1",
       "firefox: quick download queues the best quality with the captured headers");
    ok(!!qBody && !("fmt" in qBody),
       "firefox: …without a format, which is what \"best\" means to the engine");
    ok(/✓ Sent — suravidl is downloading it in best quality\./.test(nodes.status.textContent),
       "firefox: …and says the download has started");
    ok(nodes.send.disabled === true && nodes.quick.disabled === true,
       "firefox: neither door can be pressed twice");

    // — several finds: rows named, ordinals only when names collide, and
    //   the URL door on every row (v0.5.7) —
    ff.listeners.beforeRequest[0]({ tabId: 7, type: "media", url: "https://cdn/ff2.mp4" });
    await settle();
    ff.listeners.beforeRequest[0]({ tabId: 7, type: "media",
      url: "https://cdn/big-buck-bunny/1080p/master.m3u8?tok=x" });
    await settle();
    ff.listeners.beforeRequest[0]({ tabId: 7, type: "media",
      url: "https://cdn/other/Big.Buck.Bunny.2019.720p.mp4" });
    await settle();
    nodes = installDom(mkNodes());
    try { new Function(popupFull)(); }
    catch (e) {
      failures.push("firefox: the popup reload must load without throwing (" + e + ")");
    }
    await settle();
    await settle();
    ok(nodes.headline.textContent === "4 streams found on this page",
       "firefox: four finds read as four streams");
    ok(nodes.pickgroup.hidden === false && nodes.streams.children.length === 4,
       "firefox: …and offer a chooser");
    const rows = nodes.streams.children;
    const labelOf = (r) => (r && r.children[0] && r.children[0].children[1]
      ? r.children[0].children[1].textContent : "<no row>");
    // v0.5.20: newest first, and the tick is a recommendation — a manifest
    // outranks everything, because it is the whole stream.
    ok(rows[0].children[0].children[0].checked === true,
       "firefox: the recommended stream is pre-asked for");
    ok(labelOf(rows[0]) === "All qualities",
       "firefox: a master names the whole stream");
    ok(labelOf(rows[1]) === "Big Buck Bunny 2019 · 720p",
       "firefox: a real filename names the row, resolution kept");
    ok(labelOf(rows[2]) === "Stream 1" && labelOf(rows[3]) === "Stream 2",
       "firefox: identical rows still get ordinals");
    ok(rows[0].children[0].children[2] &&
       rows[0].children[0].children[2].textContent === "best",
       "firefox: …and the recommended row says why it is ticked");
    // the URL door: folded by default, unfolds the raw link, folds back
    ok(rows[0].children[2].hidden === true, "firefox: raw links start folded");
    rows[0].children[1].onclick();
    ok(rows[0].children[2].hidden === false &&
       rows[0].children[2].textContent === "https://cdn/big-buck-bunny/1080p/master.m3u8?tok=x",
       "firefox: the URL button unfolds the raw link");
    ok(rows[0].children[1].getAttribute("aria-expanded") === "true",
       "firefox: …and says it is open");
    rows[0].children[1].onclick();
    ok(rows[0].children[2].hidden === true, "firefox: and folds it back");
    rows[0].children[0].children[0].checked = false;
    rows[1].children[0].children[0].checked = true;
    await nodes.send.onclick();
    const p2 = ff.fetchCalls.filter((c) => c.url.endsWith("/handoff")).pop();
    ok(JSON.parse(p2.opts.body).url === "https://cdn/other/Big.Buck.Bunny.2019.720p.mp4",
       "firefox: the chosen stream is the one handed over");

    // — v0.40.7: tick several, and the quick door takes them all in one
    //   call — the quality door keeps its single first-ticked pick —
    nodes = installDom(mkNodes());
    try { new Function(popupFull)(); }
    catch (e) {
      failures.push("firefox: the popup reload must load without throwing (" + e + ")");
    }
    await settle();
    await settle();
    const brows = nodes.streams.children;
    brows[1].children[0].children[0].checked = true;
    brows[2].children[0].children[0].checked = true;
    if (typeof brows[2].children[0].children[0].onchange === "function") {
      brows[2].children[0].children[0].onchange();
    }
    ok(String(nodes.quick.textContent).startsWith("Queue all 3"),
       "firefox: the quick door says how many it will take");
    ff.fetchCalls.length = 0;
    await nodes.quick.onclick();
    const bCallFF = ff.fetchCalls.filter((c) => c.url.endsWith("/jobs/batch")).pop();
    const bBodyFF = bCallFF && JSON.parse(bCallFF.opts.body);
    ok(bBodyFF && bBodyFF.urls.length === 3,
       "firefox: quick download queues every ticked find in one call");
    ok(bCallFF && String(bCallFF.opts.headers.Authorization).startsWith("Bearer"),
       "firefox: …with the token");
    ok(/✓ Sent — 3 downloading at best quality/.test(nodes.status.textContent),
       "firefox: …and says how many are downloading");

    // — select all: one press ticks every row, the door flips its label —
    nodes = installDom(mkNodes());
    try { new Function(popupFull)(); }
    catch (e) {
      failures.push("firefox: the popup reload must load without throwing (" + e + ")");
    }
    await settle();
    await settle();
    nodes.allbtn.onclick();
    ok(nodes.streams.children.every((r) => r.children[0].children[0].checked),
       "firefox: Select all ticks every row");
    ok(String(nodes.allbtn.textContent) === "Select none"
       || String(nodes.allbtn.getAttribute("aria-pressed")) === "true",
       "firefox: …and the door says what a second press will do");

    // — v0.5.20: one video's streams carry their sizes, the biggest is the
    //   tick, and an audio track is named as audio — (a second video on the
    //   page is the v0.5.22 card case below) —
    const now = Date.now();
    const MB = (n) => Math.round(n * 1048576);
    ff.store.tabManifests = {};   // a fixture starts from an empty page
    ff.store.tabMedia = { 7: [
      { url: "https://cdn/reel/a.m4a?x=1", foundAt: now - 1100,
        via: "network", mime: "audio/mp4", bytes: 950000 },
      { url: "https://cdn/reel/video.mp4?x=720", foundAt: now - 950,
        via: "network", mime: "video/mp4", bytes: MB(3) },
      { url: "https://cdn/reel/video.mp4?x=1080", foundAt: now - 700,
        via: "network", mime: "video/mp4", bytes: MB(9) },
    ] };
    nodes = installDom(mkNodes());
    try { new Function(popupFull)(); }
    catch (e) {
      failures.push("v0.5.20: the popup must load with sized finds (" + e + ")");
    }
    await settle();
    await settle();
    const srows = nodes.streams.children;
    ok(srows.length === 3,
       "v0.5.20: only the newest video's own streams are rows");
    ok(nodes.headline.textContent === "3 streams found on this page",
       "v0.5.20: …and one video's streams read as one video");
    ok(/· 9 MB$/.test(labelOf(srows[0])) && srows[0].children[0].children[0].checked,
       "v0.5.20: the biggest video carries its size, and is the tick");
    ok(srows[0].children[0].children[2] &&
       srows[0].children[0].children[2].textContent === "best",
       "v0.5.20: …and says why it is ticked");
    ok(/· 3 MB$/.test(labelOf(srows[1])),
       "v0.5.20: the smaller rendition says its size too");
    ok(labelOf(srows[2]) === "Audio · 928 KB",
       "v0.5.20: an audio track is named as audio, not as a video");
    ok(nodes.onevideo.hidden === false,
       "v0.5.26: one video on the page shows its own frame above the rows");
    ff.store.tabManifests = {};   // a fixture starts from an empty page
    ff.store.tabMedia = {};

    // — v0.5.21: a reel's audio track is named Audio even though the CDN
    //   typed it video/mp4, the whole file is the pick rather than an 18 KB
    //   leftover slice, and the slice address rides the handoff as a fallback —
    const fbNow = Date.now();
    ff.store.tabManifests = {};   // a fixture starts from an empty page
    ff.store.tabMedia = { 7: [
      { url: "https://cdn.fb/q/1?efg=x", foundAt: fbNow - 500,
        via: "network", mime: "audio/mp4", bytes: 980000, alt: "" },
      { url: "https://cdn.fb/s/2?oh=2", foundAt: fbNow - 600,
        via: "network", mime: "video/mp4", bytes: 18431,
        alt: "https://cdn.fb/s/2?oh=2&bytestart=0" },
      { url: "https://cdn.fb/clip.mp4?oh=1", foundAt: fbNow - 800,
        via: "network", mime: "video/mp4", bytes: 5242880,
        alt: "https://cdn.fb/clip.mp4?oh=1&bytestart=0" },
    ] };
    nodes = installDom(mkNodes());
    try { new Function(popupFull)(); }
    catch (e) {
      failures.push("v0.5.21: the popup must load with a reel's finds (" + e + ")");
    }
    await settle();
    await settle();
    const fbRows = nodes.streams.children;
    ok(fbRows.length === 3, "v0.5.21: the reel's file and its track are separate rows");
    ok(labelOf(fbRows[2]) === "Audio · 957 KB",
       "v0.5.21: an audio-only track reads Audio, not Video");
    ok(fbRows[2] && fbRows[2].children[0].children[0].checked === false,
       "v0.5.21: …and is never the tick");
    ok(fbRows[0].children[0].children[0].checked === true &&
       fbRows[0].children[0].children[2] &&
       fbRows[0].children[0].children[2].textContent === "best",
       "v0.5.21: the whole file is the pick, not the 18 KB slice");
    await nodes.send.onclick();
    const fbCall = ff.fetchCalls.filter((c) => c.url.endsWith("/handoff")).pop();
    const fbBody = fbCall && JSON.parse(fbCall.opts.body);
    ok(fbBody && fbBody.urls.includes("https://cdn.fb/clip.mp4?oh=1"),
       "v0.5.21: the handoff carries the canonical address");
    ok(fbBody && fbBody.urls.includes("https://cdn.fb/clip.mp4?oh=1&bytestart=0"),
       "v0.5.21: …and the slice the player used, as a fallback");
    ff.store.tabManifests = {};   // a fixture starts from an empty page
    ff.store.tabMedia = {};

    // — v0.5.22: a feed holds several videos and nothing on the wire says
    //   which one is on screen, so the popup stops ticking one: a card per
    //   video, nothing chosen, and a click downloads THAT card's video —
    const cardNow = Date.now();
    ff.store.tabManifests = {};   // a fixture starts from an empty page
    ff.store.tabMedia = { 7: [
      { url: "https://cdn.fb/old.mp4?oh=7", foundAt: cardNow - 120000,
        via: "network", mime: "video/mp4", bytes: 3 * 1048576, alt: "" },
      { url: "https://cdn.fb/old.m4a?oh=6", foundAt: cardNow - 119000,
        via: "network", mime: "audio/mp4", bytes: 900000, alt: "" },
      { url: "https://cdn.fb/mid.mp4?oh=8", foundAt: cardNow - 60000,
        via: "network", mime: "video/mp4", bytes: 5 * 1048576, alt: "" },
      { url: "https://cdn.fb/new.mp4?oh=9", foundAt: cardNow - 500,
        via: "network", mime: "video/mp4", bytes: 8 * 1048576, alt: "" },
    ] };
    nodes = installDom(mkNodes());
    try { new Function(popupFull)(); }
    catch (e) {
      failures.push("v0.5.22: the popup must load with several videos (" + e + ")");
    }
    await settle();
    await settle();
    ok(nodes.cards.hidden === false && nodes.cards.children.length === 3,
       "v0.5.22: a feed shows one card per video, not a list of streams");
    ok(nodes.pickgroup.hidden === true && nodes.send.hidden === true &&
       nodes.quick.hidden === true,
       "v0.5.22: no checkbox chooser and no pre-chosen door");
    ok(nodes.headline.textContent === "3 videos found on this page" &&
       /newest find is often the next reel/.test(nodes.subline.textContent),
       "v0.5.22: …and the card says which one the newest find tends to be");
    const cards = nodes.cards.children;
    ok(/8 MB$/.test(cards[0].children[1].children[0].textContent),
       "v0.5.22: the newest card is first and carries its size");
    const acts0 = cards[0].children[1].children[1];
    ok(acts0.children[0].textContent === "Download",
       "v0.5.22: each card names its own action");
    ok(acts0.children[1].textContent === "Quality",
       "v0.5.25: …and keeps the app's quality door beside it");
    ok(nodes.streams.children.length === 0,
       "v0.5.22: nothing is ticked on the user's behalf — there is no list to tick");
    ok(nodes.cardhint.hidden === false,
       "v0.5.23: …and the list says what to do when this video is not in it");
    ok(nodes.onevideo.hidden === true,
       "v0.5.26: the card layout does not repeat a single frame above the cards");
    ff.fetchCalls.length = 0;
    await cards[2].children[1].children[1].children[0].onclick();
    const cardCall = ff.fetchCalls.filter((c) => c.url.endsWith("/jobs")).pop();
    const cardBody = cardCall && JSON.parse(cardCall.opts.body);
    ok(cardBody && cardBody.url === "https://cdn.fb/old.mp4?oh=7",
       "v0.5.22: clicking a card downloads that video, the one the person chose");
    ok(cardBody && cardBody.audio_url === "https://cdn.fb/old.m4a?oh=6",
       "v0.5.24: …with its own soundtrack, so the file is not silent");

    // the other door, on the same card: the card's video goes to the app's
    // chooser, not somebody else's (v0.5.25)
    nodes = installDom(mkNodes());
    try { new Function(popupFull)(); }
    catch (e) {
      failures.push("v0.5.25: the popup must load for the quality door (" + e + ")");
    }
    await settle();
    await settle();
    ff.fetchCalls.length = 0;
    await nodes.cards.children[1].children[1].children[1].children[1].onclick();
    const qualCall = ff.fetchCalls.filter((c) => c.url.endsWith("/handoff")).pop();
    ok(qualCall && JSON.parse(qualCall.opts.body).url === "https://cdn.fb/mid.mp4?oh=8",
       "v0.5.25: Choose quality hands over the card's own video");
    ff.store.tabManifests = {};   // a fixture starts from an empty page
    ff.store.tabMedia = {};

    // — v0.5.27: an HLS page's fragments are not videos. X serves a variant
    //   playlist beside its fMP4 init and .m4s slices; the list must offer the
    //   playlist, and the quick door must carry the audio playlist with it —
    const xNow = Date.now();
    ff.store.tabManifests = {};   // a fixture starts from an empty page
    ff.store.tabMedia = { 7: [
      { url: "https://video.twimg.com/amplify_video/1/pl/avc1/720x720/MOsW8Yq6Cu6dt5_Y.m3u8",
        foundAt: xNow - 900, via: "network", mime: "application/vnd.apple.mpegurl", bytes: 0, alt: "" },
      { url: "https://video.twimg.com/amplify_video/1/vid/avc1/0/0/720x720/5u43bC8n-gZg3YJP.mp4",
        foundAt: xNow - 880, via: "network", mime: "video/mp4", bytes: 700000, alt: "" },
      { url: "https://video.twimg.com/amplify_video/1/vid/avc1/0/3000/720x720/JEDgVfR0KiUQJVO.m4s",
        foundAt: xNow - 860, via: "network", mime: "video/mp4", bytes: 250000, alt: "" },
      { url: "https://video.twimg.com/amplify_video/1/pl/mp4a/128000/c2eI4O7dPVe-hHHj.m3u8",
        foundAt: xNow - 840, via: "network", mime: "audio/mp4", bytes: 0, alt: "" },
    ] };
    nodes = installDom(mkNodes());
    try { new Function(popupFull)(); }
    catch (e) {
      failures.push("v0.5.27: the popup must load with an HLS find list (" + e + ")");
    }
    await settle();
    await settle();
    const xrows = nodes.streams.children;
    ok(xrows.length === 2,
       "v0.5.27: the playlist and its audio are the rows; init and slices are not");
    ok(xrows[0].children[0].children[0].checked &&
       xrows[0].children[0].children[0].value.indexOf(".m3u8") !== -1 &&
       xrows[0].children[0].children[0].value.indexOf("m4a") === -1,
       "v0.5.27: the video playlist is the pick, not a fragment");
    ff.fetchCalls.length = 0;
    await nodes.quick.onclick();
    const xBody = ff.fetchCalls.filter((c) => c.url.endsWith("/jobs")).pop();
    const xSent = xBody && JSON.parse(xBody.opts.body);
    ok(xSent && xSent.url.indexOf("avc1/720x720") !== -1,
       "v0.5.27: quick download sends the playlist");
    ok(xSent && xSent.audio_url &&
       xSent.audio_url.indexOf("pl/mp4a/128000") !== -1,
       "v0.5.27: …with the page's audio playlist, so the file has sound");
    ff.store.tabManifests = {};   // a fixture starts from an empty page
    ff.store.tabMedia = {};

    // — v0.5.28: one reel, two hosts. Meta shards per object, so the picture
    //   and the sound of one reel sit on different edge hosts; the asset id in
    //   `efg` is what keeps them one video, and the download keeps its sound —
    const shardNow = Date.now();
    const efgOf = (id) => Buffer.from(JSON.stringify({ xpv_asset_id: id, vencode_tag: "dash" }))
      .toString("base64url");
    ff.store.tabManifests = {};   // a fixture starts from an empty page
    ff.store.tabMedia = { 7: [
      { url: "https://video-iad3-1.fna.fbcdn.net/o/pic.mp4?efg=" + efgOf("777"),
        foundAt: shardNow - 3000, via: "network", mime: "video/mp4",
        bytes: 5242880, alt: "", asset: "777" },
      { url: "https://video-iad3-2.fna.fbcdn.net/o/sound.m4a?efg=" + efgOf("777"),
        foundAt: shardNow - 1200, via: "network", mime: "audio/mp4",
        bytes: 900000, alt: "", asset: "777" },
    ] };
    nodes = installDom(mkNodes());
    try { new Function(popupFull)(); }
    catch (e) {
      failures.push("v0.5.28: the popup must load with a split-host reel (" + e + ")");
    }
    await settle();
    await settle();
    // one video on the page, so the rows are the layout — but the two hosts
    // are one reel, and the quick door must carry both tracks
    ok(nodes.streams.children.length === 2 && nodes.cards.hidden === true,
       "v0.5.28: a reel on two edge hosts is one video, not two");
    ff.fetchCalls.length = 0;
    await nodes.quick.onclick();
    const shardBody = ff.fetchCalls.filter((c) => c.url.endsWith("/jobs")).pop();
    const shardSent = shardBody && JSON.parse(shardBody.opts.body);
    ok(shardSent && shardSent.url.indexOf("video-iad3-1") !== -1,
       "v0.5.28: the picture is the job");
    ok(shardSent && shardSent.audio_url &&
       shardSent.audio_url.indexOf("video-iad3-2") !== -1,
       "v0.5.28: …and the sound from the other edge host rides with it");
    ff.store.tabManifests = {};   // a fixture starts from an empty page
    ff.store.tabMedia = {};

    // — v0.5.29: one poster for the tab is not a picture of every card. The
    //   fallback painted the last swept element's poster (an ad, a hover
    //   preview, a 1x1 spacer) across the whole list —
    const posterNow = Date.now();
    ff.store.tabManifests = {};   // a fixture starts from an empty page
    ff.store.tabMedia = { 7: [
      { url: "https://cdn.fb/one.mp4", foundAt: posterNow - 60000, via: "network",
        mime: "video/mp4", bytes: 3000000, alt: "", asset: "1" },
      { url: "https://cdn.fb/two.mp4", foundAt: posterNow - 1000, via: "network",
        mime: "video/mp4", bytes: 3000000, alt: "", asset: "2" },
    ] };
    ff.store.tabPoster = { 7: { url: "https://cdn.fb/poster.jpg", at: posterNow } };
    nodes = installDom(mkNodes());
    try { new Function(popupFull)(); }
    catch (e) {
      failures.push("v0.5.29: the popup must load with a tab poster (" + e + ")");
    }
    await settle();
    await settle();
    ok(nodes.cards.children.length === 2, "v0.5.29: two videos, two cards");
    ok(nodes.cards.children.every((c) => !c.children[0].style.backgroundImage),
       "v0.5.29: no card wears the page's single poster");
    ff.store.tabManifests = {};   // a fixture starts from an empty page
    ff.store.tabMedia = {};
    ff.store.tabPoster = {};

    // — v0.5.30: the page door. A friends-only reel's CDN address is signed
    //   for the player that fetched it and refuses a replay, so the one route
    //   that works is the page itself, fetched by the app with its cookies —
    ff.tabUrl = "https://www.facebook.com/reel/1234567890";
    ff.store.tabManifests = {};   // a fixture starts from an empty page
    ff.store.tabMedia = {};
    nodes = installDom(mkNodes());
    try { new Function(popupFull)(); }
    catch (e) {
      failures.push("v0.5.30: the popup must load on a reel page (" + e + ")");
    }
    await settle();
    await settle();
    ok(nodes.pagedoor.hidden === false,
       "v0.5.30: a reel page offers the page door");
    ff.fetchCalls.length = 0;
    await nodes.pagedl.onclick();
    const pageBody = ff.fetchCalls.filter((c) => c.url.endsWith("/jobs")).pop();
    const pageSent = pageBody && JSON.parse(pageBody.opts.body);
    ok(pageSent && pageSent.url === ff.tabUrl,
       "v0.5.30: the job is the page itself, not a sniffed address");
    ok(pageSent && !pageSent.audio_url,
       "v0.5.30: no sniffed audio rides a page job");

    ff.tabUrl = "https://github.com/LoLyeah/suravidl";
    nodes = installDom(mkNodes());
    try { new Function(popupFull)(); } catch (e) { /* measured above */ }
    await settle();
    await settle();
    ok(nodes.pagedoor.hidden === true,
       "v0.5.30: a page that is not a video page keeps the door shut");
    ff.store.tabManifests = {};   // a fixture starts from an empty page
    ff.store.tabMedia = {};

    // — v0.5.31: a JS-fed player is named, not denied. "Nothing playing yet"
    //   is a lie when the page is streaming through MediaSource —
    ff.tabUrl = "https://www.tiktok.com/@someone/video/123";
    ff.store.tabManifests = {};   // a fixture starts from an empty page
    ff.store.tabMedia = {};
    ff.store.tabMse = { 7: Date.now() };
    nodes = installDom(mkNodes());
    try { new Function(popupFull)(); }
    catch (e) {
      failures.push("v0.5.31: the popup must load with an MSE marker (" + e + ")");
    }
    await settle();
    await settle();
    ok(nodes.empty.hidden === false &&
       nodes.emptyHead.textContent === "This player streams through JavaScript",
       "v0.5.31: an empty page with an MSE marker says why");
    ff.store.tabMse = {};

    // — v0.49.15 (unreleased): the quick door tells the engine which page the
    //   find came from, so a silent download can retry through it. Only when
    //   the page holds ONE video — on a feed the URL names the feed —
    ff.tabUrl = "https://www.facebook.com/reel/1234567890";
    ff.store.tabManifests = {};
    ff.store.tabMedia = { 7: [
      { url: "https://cdn.fb/pic.mp4?oh=1", foundAt: Date.now() - 800,
        via: "network", mime: "video/mp4", bytes: 5242880, alt: "" },
      { url: "https://cdn.fb/snd.m4a?oh=2", foundAt: Date.now() - 700,
        via: "network", mime: "audio/mp4", bytes: 900000, alt: "" },
    ] };
    nodes = installDom(mkNodes());
    try { new Function(popupFull)(); }
    catch (e) {
      failures.push("v0.49.15: the popup must load with one video (" + e + ")");
    }
    await settle();
    await settle();
    ff.fetchCalls.length = 0;
    await nodes.quick.onclick();
    const oneBody = ff.fetchCalls.filter((c) => c.url.endsWith("/jobs")).pop();
    const oneSent = oneBody && JSON.parse(oneBody.opts.body);
    ok(oneSent && oneSent.page_url === ff.tabUrl,
       "v0.49.15: a one-video page rides with the job as page_url");

    // two videos on the page: the tab URL names the feed, not either video
    ff.store.tabMedia = { 7: [
      { url: "https://cdn.fb/a.mp4?oh=1", foundAt: Date.now() - 90000,
        via: "network", mime: "video/mp4", bytes: 3000000, alt: "" },
      { url: "https://cdn.fb/b.mp4?oh=2", foundAt: Date.now() - 1000,
        via: "network", mime: "video/mp4", bytes: 3000000, alt: "" },
    ] };
    nodes = installDom(mkNodes());
    try { new Function(popupFull)(); } catch (e) { /* measured above */ }
    await settle();
    await settle();
    ff.fetchCalls.length = 0;
    await nodes.cards.children[0].children[1].children[1].children[0].onclick();
    const feedBody = ff.fetchCalls.filter((c) => c.url.endsWith("/jobs")).pop();
    const feedSent = feedBody && JSON.parse(feedBody.opts.body);
    ok(feedSent && !feedSent.page_url,
       "v0.49.15: a feed's card sends no page_url");
    ff.store.tabMedia = {};

    // — v0.5.33 (unreleased): no token means nothing works, and the popup says
    //   so before a person presses a door that can only 401 —
    ff.store.engineToken = "";
    ff.store.tabMedia = {};
    nodes = installDom(mkNodes());
    try { new Function(popupFull)(); }
    catch (e) {
      failures.push("v0.5.33: the popup must load without a token (" + e + ")");
    }
    await settle();
    await settle();
    ok(nodes.token.hidden === false &&
       nodes.found.hidden === true && nodes.empty.hidden === true,
       "v0.5.33: no token says so, instead of showing a list it cannot send");
    ok(nodes.pagedoor.hidden === true,
       "v0.5.33: …and the page door is off too");
    ok(typeof nodes.tokenOpts.onclick === "function",
       "v0.5.33: the plate opens the token settings");

    ff.store.engineToken = "test-token";
    nodes = installDom(mkNodes());
    try { new Function(popupFull)(); } catch (e) { /* measured above */ }
    await settle();
    await settle();
    ok(nodes.token.hidden === true,
       "v0.5.33: a configured install never sees that plate");
    ff.store.tabMedia = {};

    // — unreleased: an app that expects a newer extension says so, instead of
    //   failing one door at a time —
    ff.minExtension = "9.9.9";
    nodes = installDom(mkNodes());
    try { new Function(popupFull)(); }
    catch (e) {
      failures.push("handshake: the popup must load against a newer app (" + e + ")");
    }
    await settle();
    await settle();
    ok(nodes.oldext.hidden === false && nodes.found.hidden === true,
       "handshake: an out-of-date extension is told, before any door");
    ok(/9\.9\.9/.test(nodes.oldextSay.textContent),
       "handshake: …and the plate names the version the app needs");
    ok(/older than the app/.test(nodes.oldextHead.textContent) &&
       /extensions page/.test(nodes.oldextHint.textContent),
       "handshake: …and headline/hint name the extension as the side to update");
    ff.minExtension = "0.5.24";

    // — unreleased: the other direction. A newer extension with an older app
    //   is a mismatch too, and the popup says which side to update —
    ff.api = 1;
    nodes = installDom(mkNodes());
    try { new Function(popupFull)(); }
    catch (e) {
      failures.push("handshake: the popup must load against an older app (" + e + ")");
    }
    await settle();
    await settle();
    ok(nodes.oldext.hidden === false && nodes.found.hidden === true,
       "handshake: an app older than this extension is named, not stumbled into");
    ok(/newer than the app/.test(nodes.oldextSay.textContent),
       "handshake: …and the plate says which side to update");
    ok(/app needs an update/.test(nodes.oldextHead.textContent) &&
       /Update suravidl from its own window/.test(nodes.oldextHint.textContent),
       "handshake: …and headline/hint no longer contradict the body");
    ff.api = 2;

    // — the popup mirrors the engine's jobs, notes and all (v0.5.12) —
    nodes = installDom(mkNodes());
    try { new Function(popupFull)(); }
    catch (e) {
      failures.push("firefox: the popup reload must load without throwing (" + e + ")");
    }
    await settle();
    await settle();
    ok(nodes.recent.hidden === false && nodes.recentList.children.length === 3,
       "firefox: the mirror lists the recent jobs");
    ok(nodes.recentList.children[0].children[2].textContent === "Done" &&
       nodes.recentList.children[2].children[2].textContent === "Downloading",
       "firefox: …newest first, in the app's words");
    ok(String(nodes.recentList.children[1].textContent).indexOf("thumbnail") !== -1,
       "firefox: …and a caveat note rides under its job");

    // — a tab walking to a new page resets its list (same bug, this flavor) —
    ff.listeners.beforeRequest[0]({ tabId: 8, type: "media", url: "https://cdn/ff-old-page" });
    await settle();
    let ffGot = await sendToBg({ type: "getMedia", tabId: 8 });
    ok(ffGot.items.length === 1, "firefox: a find is kept while its page is open");
    ff.onUpdated[0](8, { url: "https://newsite/watch?v=2" });
    await settle();
    ffGot = await sendToBg({ type: "getMedia", tabId: 8 });
    ok(ffGot.items.length === 0, "firefox: navigating the tab empties its finds");

    // — engine down: one thing to fix, not a list you cannot send —
    ff.healthOk = false;
    nodes = installDom(mkNodes());
    try { new Function(popupFull)(); }
    catch (e) {
      failures.push("firefox: the popup reload must load without throwing (" + e + ")");
    }
    await settle();
    await settle();
    ok(nodes.down.hidden === false && nodes.found.hidden === true,
       "firefox: a dead engine shows exactly one thing to fix");
    ff.healthOk = true;

    // — nothing playing: the plate offers its own way out —
    ff.store.tabManifests = {};   // a fixture starts from an empty page
    ff.store.tabMedia = {};
    nodes = installDom(mkNodes());
    try { new Function(popupFull)(); }
    catch (e) {
      failures.push("firefox: the popup reload must load without throwing (" + e + ")");
    }
    await settle();
    await settle();
    ok(nodes.empty.hidden === false && nodes.found.hidden === true,
       "firefox: an empty page shows the nothing-playing plate");
    ok(nodes.rescan !== null, "firefox: …with its Check again button");

    nodes.optsLink.onclick({ preventDefault() {} });
    ok(optsOpened, "firefox: the options link opens the options page");

    // — v0.51: /match drives the page door and the "Links on this page" panel —
    // 5. a tab URL outside PAGE_HOSTS opens the door when /match accepts it
    ff.store.tabManifests = {};
    ff.store.tabMedia = {};
    ff.pageLinks = [];
    ff.tabUrl = "https://peertube.example.org/w/abc123";
    ff.matchMap = { "https://peertube.example.org/w/abc123": "PeerTube" };
    nodes = installDom(mkNodes());
    try { new Function(popupFull)(); }
    catch (e) { failures.push("match: popup must load for /match door (" + e + ")"); }
    await settle();
    await settle();
    ok(nodes.pagedoor.hidden === false,
       "match: a tab URL /match accepts shows the page door even outside PAGE_HOSTS");

    // 6. when /match fails, the old host+path heuristic keeps the door working
    ff.matchFail = "throw";
    ff.tabUrl = "https://www.youtube.com/watch?v=dQw4w9WgXcQ";
    nodes = installDom(mkNodes());
    try { new Function(popupFull)(); }
    catch (e) { failures.push("match: popup must load on /match failure (" + e + ")"); }
    await settle();
    await settle();
    ok(nodes.pagedoor.hidden === false,
       "match: fallback heuristic still shows the door for a YouTube watch URL when /match fails");
    ff.matchFail = "";

    // 7. Links on this page: sends <= 25 URLs in one /match call, renders only
    //    matches with trimmed <=80-char label + host + Send button, and Send posts /jobs
    ff.tabUrl = "https://blog.example.com/roundup";
    const longTitle = "   " + "A".repeat(100) + "   ";
    const extraLinks = Array.from({ length: 30 }, (_, i) => ({
      url: "https://example.org/post/" + i,
      text: "Post " + i,
    }));
    ff.pageLinks = [
      { url: "https://www.youtube.com/watch?v=dQw4w9WgXcQ", text: longTitle },
      { url: "https://www.youtube.com/watch?v=dQw4w9WgXcQ", text: "Duplicate YT" },
      { url: "https://blog.example.com/roundup", text: "Self link" },
      { url: "mailto:hi@example.com", text: "Mail" },
      { url: "https://vimeo.com/7654321", text: "  Cool Vimeo   Clip  " },
      ...extraLinks,
    ];
    ff.matchMap = {
      "https://www.youtube.com/watch?v=dQw4w9WgXcQ": "youtube",
      "https://vimeo.com/7654321": "vimeo",
    };
    ff.fetchCalls.length = 0;
    nodes = installDom(mkNodes());
    try { new Function(popupFull)(); }
    catch (e) { failures.push("match: popup must load with pageLinks (" + e + ")"); }
    await settle();
    await settle();
    const linkMatchCalls = ff.fetchCalls
      .filter((c) => c.url.endsWith("/match"))
      .map((c) => JSON.parse(c.opts.body || "{}").urls || [])
      .filter((urls) => urls.length > 1 || (urls.length === 1 && urls[0] !== ff.tabUrl));
    ok(linkMatchCalls.length === 1,
       "match: links panel sends exactly one /match request");
    ok(linkMatchCalls[0] && linkMatchCalls[0].length === 25,
       "match: links panel caps the /match request at 25 URLs");
    ok(nodes.pagelinks.hidden === false && nodes.pagelinksChecking.hidden === true,
       "match: links panel shows matches and hides the checking message");
    const linkRows = nodes.pagelinksList.children;
    ok(linkRows.length === 2,
       "match: links panel renders only the matched anchors");
    ok(linkRows[0].children[0].children[0].textContent === "A".repeat(80),
       "match: anchor label is trimmed and capped at 80 chars");
    ok(linkRows[0].children[0].children[1].textContent === "youtube.com",
       "match: host sits underneath the label");
    ok(linkRows[1].children[0].children[0].textContent === "Cool Vimeo Clip" &&
       linkRows[1].children[0].children[1].textContent === "vimeo.com",
       "match: whitespace is collapsed in the second matched anchor");
    ff.fetchCalls.length = 0;
    await linkRows[1].children[1].onclick();
    const linkJobCall = ff.fetchCalls.filter((c) => c.url.endsWith("/jobs")).pop();
    const linkJobBody = linkJobCall && JSON.parse(linkJobCall.opts.body);
    ok(linkJobBody && linkJobBody.url === "https://vimeo.com/7654321",
       "match: clicking Send posts a job with that link's URL");
    ok(/✓ Sent/.test(nodes.status.textContent),
       "match: Send updates the popup status");

    // 8. In-flight shows "Checking links…", and no matches hides the panel
    let releaseLinksMatch;
    ff.matchMap = {};
    ff.pageLinks = [{ url: "https://example.org/nothing", text: "Plain link" }];
    ff.matchHook = (_url, opts) => {
      const urls = (JSON.parse(opts.body || "{}").urls) || [];
      if (urls.length === 1 && urls[0] === ff.tabUrl) {
        return Promise.resolve({
          ok: true, status: 200,
          json: async () => ({ matches: [{ url: urls[0], extractor: null }] }),
        });
      }
      return new Promise((resolve) => { releaseLinksMatch = resolve; });
    };
    nodes = installDom(mkNodes());
    try { new Function(popupFull)(); }
    catch (e) { failures.push("match: popup must load with no-match links (" + e + ")"); }
    await settle();
    ok(nodes.pagelinks.hidden === false && nodes.pagelinksChecking.hidden === false &&
       nodes.pagelinksChecking.textContent === "Checking links…",
       "match: while /match is in flight, Checking links… is shown");
    releaseLinksMatch({
      ok: true, status: 200,
      json: async () => ({ matches: [{ url: "https://example.org/nothing", extractor: null }] }),
    });
    await settle();
    await settle();
    ok(nodes.pagelinks.hidden === true && nodes.pagelinksChecking.hidden === true,
       "match: when nothing matches, the links panel stays hidden");
    ff.matchHook = null;
    ff.pageLinks = [];

    // 9. an unsupported site with nothing playable keeps the door shut: a
    //    match is evidence, and its absence with no media is evidence too
    ff.matchMap = {};
    ff.tabUrl = "https://blog.example.com/post";
    ff.store.tabMedia = {};
    ff.store.tabMse = {};
    nodes = installDom(mkNodes());
    try { new Function(popupFull)(); }
    catch (e) { failures.push("match: popup must load with no door (" + e + ")"); }
    await settle();
    await settle();
    ok(nodes.pagedoor.hidden === true,
       "match: no extractor and nothing playing leaves no door");

    // 10. an unsupported site whose player is fed by JavaScript: there is no
    //     URL to sniff, and yt-dlp's generic extractor (with the app's
    //     cookies) is the honest route — no match is not "cannot download"
    ff.store.tabMse = { 7: Date.now() };
    nodes = installDom(mkNodes());
    try { new Function(popupFull)(); }
    catch (e) { failures.push("match: popup must load with an MSE door (" + e + ")"); }
    await settle();
    await settle();
    ok(nodes.pagedoor.hidden === false,
       "match: a JavaScript-fed player on an unsupported site still offers the page door");

    // 11. the same for a sniffed stream on an unsupported site
    ff.store.tabMse = {};
    ff.store.tabMedia = { 7: [
      { url: "https://cdn.example/v.mp4", foundAt: Date.now(),
        via: "network", mime: "video/mp4", bytes: 1024 },
    ] };
    nodes = installDom(mkNodes());
    try { new Function(popupFull)(); }
    catch (e) { failures.push("match: popup must load with a sniffed door (" + e + ")"); }
    await settle();
    await settle();
    ok(nodes.pagedoor.hidden === false,
       "match: a sniffed stream on an unsupported site keeps the page door");
    ff.store.tabMedia = {};
    ff.matchMap = null;
    ff.tabUrl = "https://example.com/";
  }

  globalThis.chrome = saved.chrome;
  globalThis.browser = saved.browser;
  globalThis.fetch = saved.fetch;
  globalThis.document = saved.document;
}


// — v0.5.13: the page side. The content script reads the PLAYER itself — a
//   source the player pointed at is evidence whatever it looks like, even
//   when the element never requested anything; blob/MSE sources are proof of
//   streaming, not finds; and the scan recovers what ran before it loaded —
{
  const pageSrc = readFileSync(join(here, "pagefind.js"), "utf8");
  const realSetTimeout = setTimeout;
  const runPage = ({ els = [], entries = [], patterns = ["mp4", "m3u8"] } = {}) => {
    const sent = [];
    const observers = [];
    const doc = {
      querySelectorAll: (sel) =>
        els.filter((e) => sel.toLowerCase().includes(e.tagName.toLowerCase())),
      documentElement: { node: true },
    };
    class FakeMO { constructor(cb) { observers.push(cb); } observe() {} }
    const api = {
      runtime: { sendMessage: (m) => sent.push(m) },
      storage: { local: { get: () => Promise.resolve({ patterns }) } },
    };
    new Function("chrome", "browser", "document", "location", "performance",
      "MutationObserver", "URL", "setTimeout", "addEventListener", pageSrc)(
      api, undefined, doc, { href: "https://site/watch" },
      { getEntriesByType: () => entries }, FakeMO, URL,
      (fn) => realSetTimeout(fn, 0), () => {});
    return { sent, observers };
  };

  const els = [
    { tagName: "VIDEO", currentSrc: "https://cdn/from-player-noext", src: "" },
    { tagName: "VIDEO", currentSrc: "blob:https://site/abcd", src: "" },
    { tagName: "SOURCE", currentSrc: "", src: "/relative/stream.mp4" },
  ];
  const r = runPage({
    els,
    entries: [
      { name: "https://cdn/timeline.m3u8?tok=1", initiatorType: "fetch" },
      { name: "https://cdn/logo.png", initiatorType: "img" },
      { name: "https://cdn/timeline-noext", initiatorType: "video" },
    ],
  });
  await settle();
  ok(r.sent.length && r.sent.every((m) => m.type === "pageFind" || m.type === "pageMse"),
     "page side: reports are finds and markers, nothing else");
  ok(r.sent.some((m) => m.url === "https://cdn/from-player-noext" && m.via === "player"),
     "page side: a player source is reported whatever it looks like");
  ok(!r.sent.some((m) => /^blob:/.test(m.url)),
     "page side: a blob source is not a find");
  ok(r.sent.some((m) => m.url === "https://site/relative/stream.mp4"),
     "page side: a relative source resolves against the page");
  ok(r.sent.some((m) => m.url === "https://cdn/timeline.m3u8?tok=1" && m.via === "scan"),
     "page side: the timeline scan reports a pattern match");
  ok(r.sent.some((m) => m.url === "https://cdn/timeline-noext" && m.via === "player"),
     "page side: a video-initiated timeline request is evidence");
  ok(!r.sent.some((m) => m.url === "https://cdn/logo.png"),
     "page side: the scan keeps network noise out");
  ok(r.sent.filter((m) => m.type === "pageMse").length === 1,
     "page side: a blob source is reported once as an MSE marker (v0.5.31)");

  const late = [];
  const r2 = runPage({ els: late });
  late.push({ tagName: "VIDEO", currentSrc: "https://cdn/late-player", src: "" });
  r2.observers[0]();
  await settle();
  ok(r2.sent.some((m) => m.url === "https://cdn/late-player"),
     "page side: the observer catches a player added later");

  // — v0.51: pageLinks synchronous listener in pagefind.js —
  let pageMsgListener = null;
  const anchorEls = [
    { tagName: "A", getAttribute: () => "/watch?v=rel1", textContent: "  Relative Video  " },
    { tagName: "A", getAttribute: () => "https://youtu.be/abc", textContent: "First YT" },
    { tagName: "A", getAttribute: () => "https://youtu.be/abc", textContent: "Dup YT" },
    { tagName: "A", getAttribute: () => "https://site/watch", textContent: "Current page" },
    { tagName: "A", getAttribute: () => "#comments", textContent: "Fragment" },
    { tagName: "A", getAttribute: () => "mailto:hi@site.com", textContent: "Mail" },
    { tagName: "A", getAttribute: () => { throw new Error("hostile"); }, textContent: "Boom" },
    ...Array.from({ length: 45 }, (_, i) => ({
      tagName: "A", getAttribute: () => "https://other.example/" + i, textContent: "L" + i,
    })),
  ];
  const linkDoc = {
    querySelectorAll: (sel) => (sel === "a[href]" ? anchorEls : []),
    documentElement: { node: true },
    baseURI: "https://site/watch",
  };
  const linkApi = {
    runtime: {
      sendMessage: () => {},
      onMessage: { addListener: (fn) => { pageMsgListener = fn; } },
    },
    storage: { local: { get: () => Promise.resolve({ patterns: [] }) } },
  };
  new Function("chrome", "browser", "document", "location", "performance",
    "MutationObserver", "URL", "setTimeout", "addEventListener", pageSrc)(
    linkApi, undefined, linkDoc, { href: "https://site/watch" },
    { getEntriesByType: () => [] }, class { observe() {} }, URL,
    (fn) => realSetTimeout(fn, 0), () => {});
  let linkReply = null;
  const keptOpen = pageMsgListener({ type: "pageLinks" }, {}, (r) => { linkReply = r; });
  ok(keptOpen === false, "page side: pageLinks answers synchronously (returns false)");
  ok(linkReply && Array.isArray(linkReply.links) && linkReply.links.length === 40,
     "page side: pageLinks caps results at 40 unique http(s) links");
  ok(linkReply.links[0].url === "https://site/watch?v=rel1" &&
     linkReply.links[0].text === "Relative Video",
     "page side: pageLinks resolves relative URLs and trims text");
  ok(!linkReply.links.some((l) => l.url === "https://site/watch" || l.url.startsWith("mailto:")),
     "page side: pageLinks skips the current page URL and non-http schemes");
}

// — v0.5.12: the chooser's boxes are drawn as checkboxes (squares with a
//   tick) — this list is multi-select, and circles promise one choice —
const cssSrc = readFileSync(join(here, "popup.css"), "utf8");
const pickBlock = (/\.pickline input \{([^}]*)\}/.exec(cssSrc) || [])[1] || "";
ok(pickBlock && !/border-radius:\s*50%/.test(pickBlock),
   "the pick rows' boxes are not drawn as radio circles");
ok(/\.pickline input:checked::after \{[\s\S]{0,220}?border-left: 2px solid[\s\S]{0,220}?rotate\(-45deg\)/.test(cssSrc),
   "…they are squares with a tick");

// — UX-21: pairing copy, flat Save button, and Options /version connection test —
{
  const popupHtml = readFileSync(join(here, "popup.html"), "utf8");
  const optsHtml = readFileSync(join(here, "options.html"), "utf8");
  const optsCss = readFileSync(join(here, "options.css"), "utf8");
  const optsJs = readFileSync(join(here, "options.js"), "utf8");
  ok(!/Show token/.test(popupHtml) && !/Show token/.test(optsHtml) && !/Show token/.test(i18nSrc),
     "UX-21: extension copy no longer references nonexistent 'Show token'");
  ok(popupHtml.includes("API token → Copy") && optsHtml.includes("API token → Copy"),
     "UX-21: pairing copy points to API token → Copy");
  ok(optsCss.includes("background: var(--accent);") && !/linear-gradient\(/.test(optsCss),
     "UX-21: options Save button is flat var(--accent)");

  const optNodes = {
    ver: { textContent: "" },
    engineUrl: { value: "http://127.0.0.1:8787" },
    engineToken: { value: "good-tok", type: "password", addEventListener() {} },
    tokenWarn: { hidden: true },
    reveal: { onclick: null, textContent: "Show" },
    engineForm: { onsubmit: null },
    save: { onclick: null },
    msg: { textContent: "", className: "msg" },
  };
  const savedDoc = globalThis.document;
  const savedFetch = globalThis.fetch;
  globalThis.document = { getElementById: (id) => optNodes[id] || null };
  let mode = "ok";
  globalThis.fetch = async (url, opts = {}) => {
    if (url.endsWith("/version")) {
      if (mode === "ok") {
        ok(opts.headers && opts.headers.Authorization === "Bearer good-tok",
           "UX-21: options test sends Bearer token to /version");
        return { ok: true, status: 200, json: async () => ({ engine: "0.50.4" }) };
      }
      if (mode === "401") return { ok: false, status: 401, json: async () => ({}) };
      throw new Error("ECONNREFUSED");
    }
    return { ok: false, status: 404, json: async () => ({}) };
  };
  try {
    new Function(i18nSrc + "\n" + optsJs)();
    await settle();
    optNodes.engineToken.value = "good-tok";
    mode = "ok";
    await optNodes.save.onclick();
    ok(optNodes.msg.textContent === "Connected to suravidl v0.50.4" && optNodes.msg.className === "msg",
       "UX-21: options Save reports connected version");
    mode = "401";
    await optNodes.save.onclick();
    ok(/401/.test(optNodes.msg.textContent) && optNodes.msg.className.includes("bad"),
       "UX-21: options Save reports rejected token (401)");
    mode = "down";
    await optNodes.save.onclick();
    ok(/isn't running/.test(optNodes.msg.textContent) && optNodes.msg.className.includes("warn"),
       "UX-21: options Save reports saved-but-not-running when offline");
  } finally {
    globalThis.document = savedDoc;
    globalThis.fetch = savedFetch;
  }
}

// — UX2-01: failed ("error") jobs label as Failed, missing ID strings, header pill door —
{
  const popupHtml = readFileSync(join(here, "popup.html"), "utf8");
  const popupCss = readFileSync(join(here, "popup.css"), "utf8");
  ok(/\.recent-row\.st-error\s+\.rdot/.test(popupCss) && /background:\s*var\(--err\)/.test(popupCss),
     "UX2-01: popup.css styles .recent-row.st-error .rdot with var(--err)");
  ok(/<button[^>]*class="engine"[^>]*id="engine"/.test(popupHtml),
     "UX2-01: header engine pill is an interactive <button>");

  // Missing Indonesian keys in i18n.js
  const idChecks = [
    ["{n} audio", "{n} audio"],
    ["Hide the separate streams", "Sembunyikan stream terpisah"],
    ["Show the {n} separate streams", "Tampilkan {n} stream terpisah"],
    ["Open suravidl", "Buka suravidl"],
  ];
  for (const [en, id] of idChecks) {
    const idDict = new Function("const navigator = { language: 'id-ID' };\n" + i18nSrc + "\nreturn t;")();
    ok(idDict(en, { n: 3 }) === id.replace("{n}", "3"),
       `UX2-01: i18n ID translates "${en}"`);
  }

  // Runtime check: STATE_WORD.error -> "Failed" and clicking #engine opens ENGINE_BASE
  const mkNode = (tag) => {
    const n = {
      tagName: tag || "div",
      className: "",
      textContent: "",
      hidden: false,
      disabled: false,
      title: "",
      children: [],
      attrs: {},
      setAttribute(k, v) { this.attrs[k] = v; },
      getAttribute(k) { return this.attrs[k]; },
      append(...cs) { this.children.push(...cs); },
      onclick: null,
    };
    return n;
  };
  const nodeMap = {
    engine: mkNode("button"),
    engineText: mkNode("span"),
    found: mkNode("section"),
    empty: mkNode("section"),
    down: mkNode("section"),
    oldext: mkNode("section"),
    oldextHead: mkNode("h1"),
    oldextSay: mkNode("p"),
    oldextHint: mkNode("p"),
    token: mkNode("section"),
    tokenOpts: mkNode("button"),
    recent: mkNode("section"),
    recentList: mkNode("div"),
    pagedoor: mkNode("div"),
    pagedl: mkNode("button"),
    pagelinks: mkNode("section"),
    pagelinksChecking: mkNode("p"),
    pagelinksList: mkNode("div"),
    retry: mkNode("button"),
    rescan: mkNode("button"),
    optsLink: mkNode("a"),
    ver: mkNode("span"),
  };
  const openedTabs = [];
  let focusOk = true;
  let focusCalls = 0;
  const savedDoc = globalThis.document;
  const savedBrowser = globalThis.browser;
  const savedChrome = globalThis.chrome;
  globalThis.browser = undefined;
  globalThis.chrome = {
    runtime: {
      getManifest: () => ({ version: "0.5.36" }),
      openOptionsPage: () => {},
      sendMessage: async (msg) => {
        if (msg.type === "focusApp") {
          focusCalls += 1;
          return { ok: focusOk };
        }
        if (msg.type === "engineState") {
          return { ok: true, hasToken: true, api: 2, version: "0.50.4", url: "http://127.0.0.1:8787/" };
        }
        if (msg.type === "recentJobs") {
          return {
            ok: true,
            jobs: [
              { id: "j1", title: "Broken clip", status: "error", url: "https://example.com/v" },
              { id: "j2", title: "Legacy fail", status: "failed", url: "https://example.com/v2" },
            ],
          };
        }
        if (msg.type === "getMedia") return { items: [], poster: "", mse: false };
        return {};
      },
    },
    tabs: {
      query: async () => [{ id: 1, url: "https://example.com" }],
      create: (opts) => { openedTabs.push(opts.url); },
    },
  };
  globalThis.document = {
    getElementById: (id) => nodeMap[id] || null,
    createElement: (t) => mkNode(t),
    querySelector: () => null,
  };
  try {
    new Function(i18nSrc + "\n" + popupSrc)();
    await settle();
    await settle();
    const rows = nodeMap.recentList.children;
    ok(rows.length === 2, "UX2-01: recentList renders both error and failed jobs");
    ok(rows[0].className === "recent-row st-error is-link" && rows[0].tagName === "button" &&
       rows[0].children[2].textContent === "Failed",
       "UX2-01: status 'error' renders clickable st-error button and label 'Failed' (not 'Queued')");
    ok(rows[1].className === "recent-row st-failed is-link" && rows[1].tagName === "button" &&
       rows[1].children[2].textContent === "Failed",
       "UX2-01: status 'failed' continues to render clickable 'Failed'");
    ok(nodeMap.engine.disabled === false && nodeMap.engine.title === "Open suravidl" &&
       nodeMap.engine.getAttribute("aria-label") === "suravidl engine ready — Open suravidl",
       "UX2-01: ready engine pill is enabled with Open suravidl tooltip and accessible aria-label");
    focusOk = true;
    await nodeMap.engine.onclick();
    await settle();
    ok(focusCalls === 1 && openedTabs.length === 0,
       "UX2-01/EXT-15: focusApp ok focuses desktop app without opening a new tab");
    focusOk = false;
    await nodeMap.engine.onclick();
    await settle();
    ok(focusCalls === 2 && openedTabs.length === 1 && openedTabs[0] === "http://127.0.0.1:8787",
       "UX2-01/EXT-15: focusApp failure (501/offline) falls back to tabs.create");
    focusOk = true;
    await rows[0].onclick();
    await settle();
    ok(focusCalls === 3 && openedTabs.length === 1,
       "EXT-06/15: clicking a failed recent row tries focusApp first");
    focusOk = false;
    await rows[0].onclick();
    await settle();
    ok(focusCalls === 4 && openedTabs.length === 2 && openedTabs[1] === "http://127.0.0.1:8787",
       "EXT-06/15: clicking a failed recent row falls back to tabs.create");
  } finally {
    globalThis.document = savedDoc;
    globalThis.browser = savedBrowser;
    globalThis.chrome = savedChrome;
  }
}

// — EXT-22: Top 6 contracts (i18n parity, CSS guards, selection honesty,
//   sendPageUrl recovery, Firefox Options/menus, cleanup, rescan, instant paint) —
{
  const popupHtml = readFileSync(join(here, "popup.html"), "utf8");
  const popupCss = readFileSync(join(here, "popup.css"), "utf8");
  const optsHtml = readFileSync(join(here, "options.html"), "utf8");
  const optsJs = readFileSync(join(here, "options.js"), "utf8");
  const ffManifest = JSON.parse(readFileSync(join(here, "firefox", "manifest.json"), "utf8"));
  const pageSrc = readFileSync(join(here, "pagefind.js"), "utf8");

  // 1. i18n completeness + dead-key gate (EN + ID)
  const dict = new Function(i18nSrc + "\nreturn I18N;")();
  const usedKeys = new Set();
  for (const text of [popupHtml, optsHtml, popupSrc, optsJs]) {
    for (const m of text.matchAll(/data-i18n(?:-ph)?="([^"]+)"/g)) usedKeys.add(m[1]);
    for (const m of text.matchAll(/\bt\(\s*"([^"]+)"/g)) usedKeys.add(m[1]);
  }
  const swMatch = /const STATE_WORD = \{([\s\S]*?)\};/.exec(popupSrc);
  if (swMatch) {
    for (const m of swMatch[1].matchAll(/:\s*"([^"]+)"/g)) usedKeys.add(m[1]);
  }
  for (const m of optsJs.matchAll(/t\(hidden\s*\?\s*"([^"]+)"\s*:\s*"([^"]+)"\)/g)) {
    usedKeys.add(m[1]);
    usedKeys.add(m[2]);
  }
  const missingKeys = [...usedKeys].filter((k) => !(k in dict));
  const deadKeys = Object.keys(dict).filter((k) => !usedKeys.has(k));
  ok(missingKeys.length === 0, "EXT-22: no missing i18n keys (" + missingKeys.join(", ") + ")");
  ok(deadKeys.length === 0, "EXT-22: no unused i18n keys (" + deadKeys.join(", ") + ")");
  ok(dict["All qualities"] === "Semua kualitas", "EXT-08: 'All qualities' translates to ID");
  ok(dict["Stopped"] === "Berhenti", "EXT-06: ID 'Stopped' matches app ('Berhenti')");
  ok(dict["Interrupted"] === "Terputus", "EXT-06: ID 'Interrupted' translates to 'Terputus'");
  ok(/Token API → Salin/.test(dict["In the app: Settings → Authentication → API token → Copy."]),
     "EXT-08: ID pairing copy uses 'Token API → Salin'");
  ok(!/API token/.test(dict["In the app: Settings → Authentication → API token → Copy. Paste it into the extension's options."]),
     "EXT-08: ID popup pairing copy uses 'Token API' consistently");
  ok(popupHtml.includes("GitHub\u00a0↗") && optsHtml.includes("GitHub\u00a0↗") &&
     dict["Get suravidl from GitHub\u00a0↗"] === "Dapatkan suravidl dari GitHub\u00a0↗",
     "EXT-08: GitHub arrow uses non-breaking space");

  // 2. CSS cascade, [hidden], layout order, a11y landmarks, manifest flag, contrast
  ok(/\[hidden\]\s*\{\s*display:\s*none\s*!important;\s*\}/.test(popupCss),
     "EXT-01: popup.css enforces [hidden] { display: none !important; }");
  ok(/\.ghost\.linksend\s*\{[^}]*margin-top:\s*0;[^}]*height:\s*28px;/.test(popupCss),
     "EXT-02: .ghost.linksend beats .ghost for margin-top and height");
  ok(/\.cdl,\s*\.cqual\s*\{[^}]*min-height:\s*26px;/.test(popupCss),
     "EXT-10: card buttons meet >=26px target height");
  ok(/\.recent-row\.st-interrupted\s+\.rdot/.test(popupCss),
     "EXT-06: interrupted status dot uses error color rule");
  ok(popupHtml.indexOf('id="status"') < popupHtml.indexOf('id="recent"'),
     "EXT-03: #status appears above #recent in popup.html");
  ok(/<title>suravidl<\/title>/.test(popupHtml),
     "EXT-17: popup.html defines a <title>");
  ok(/<section[^>]*id="recent"[^>]*>\s*<h2\b/.test(popupHtml),
     "EXT-17: #recent uses <h2> instead of a second <h1>");
  ok(optsHtml.includes('data-i18n="suravidl — engine"') &&
     optsHtml.includes('data-i18n="suravidl · engine"') &&
     optsHtml.includes('aria-pressed="false"'),
     "EXT-08/17: options.html localizes title/brand and adds reveal aria-pressed");
  ok(ffManifest.options_ui && ffManifest.options_ui.open_in_tab === true,
     "EXT-11: Firefox manifest opens options_ui in a tab");

  // WCAG 2.1 contrast check for --text, --muted, --dim on --bg, .plate, .card:hover
  const parseHex = (h) => [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16));
  const blend = (bgRgb, fgRgb, a) => bgRgb.map((b, i) => Math.round(fgRgb[i] * a + b * (1 - a)));
  const lum = (rgb) => {
    const [r, g, b] = rgb.map((v) => {
      const c = v / 255;
      return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
    });
    return 0.2126 * r + 0.7152 * g + 0.0722 * b;
  };
  const cr = (a, b) => {
    const [lo, hi] = [lum(a), lum(b)].sort((x, y) => x - y);
    return (hi + 0.05) / (lo + 0.05);
  };
  const bgHex = (/--bg:\s*(#[0-9a-fA-F]{6})/.exec(popupCss) || [])[1];
  const dimHex = (/--dim:\s*(#[0-9a-fA-F]{6})/.exec(popupCss) || [])[1];
  const bgRgb = parseHex(bgHex);
  const plateRgb = blend(bgRgb, [232, 236, 240], 0.05);
  const hoverRgb = blend(plateRgb, [232, 236, 240], 0.09);
  ok(cr(parseHex(dimHex), hoverRgb) >= 4.5,
     "EXT-17: --dim clears 4.5:1 contrast even on .card:hover (" + cr(parseHex(dimHex), hoverRgb).toFixed(2) + ":1)");

  // 3. Popup DOM contract tests (zero-checked, collapsed master, empty #onevideo,
  //    card busy state, sendPageUrl ID errors + recent refresh + Download->Sent,
  //    recentJobs error/interrupted, instant paint before slow shape, empty skip, rescan)
  const makeEl = (tag = "div") => {
    const obj = {
      tagName: tag, hidden: false, className: "", value: "", src: "", style: {},
      checked: false, disabled: false, name: "", type: "", title: "",
      onclick: null, onchange: null, children: [],
      _attrs: {}, _text: "",
      classList: {
        _s: new Set(),
        add(...cs) { for (const c of cs) this._s.add(c); },
        remove(...cs) { for (const c of cs) this._s.delete(c); },
        contains(c) { return this._s.has(c); },
        toggle(c, on) { on ? this._s.add(c) : this._s.delete(c); },
      },
      setAttribute(k, v) { this._attrs[k] = String(v); },
      getAttribute(k) { return (k in this._attrs) ? this._attrs[k] : null; },
      append(...kids) { this.children.push(...kids); },
      appendChild(k) { this.children.push(k); },
      scrollIntoView() { this._scrolled = true; },
      querySelector(sel) {
        const find = (node) => {
          for (const c of node.children || []) {
            if (c.tagName === "input") return c;
            const d = find(c);
            if (d) return d;
          }
          return null;
        };
        return sel.includes("input") ? find(this) : null;
      },
      set textContent(v) { this._text = v; if (v === "") this.children = []; },
      get textContent() { return this._text; },
    };
    return obj;
  };
  const allPopupIds = [
    "engine", "engineText", "found", "site", "favicon", "hostline",
    "headline", "subline", "pickgroup", "streams", "foldline", "cards",
    "cardhint", "onevideo", "onethumb", "onemeta", "send",
    "empty", "down", "retry", "rescan", "quick", "status",
    "optsLink", "ver", "allbtn", "recent", "recentList",
    "pagedoor", "pagedl", "pagelinks", "pagelinksChecking", "pagelinksList",
    "emptyHead", "emptySub", "token", "tokenOpts",
    "oldext", "oldextHead", "oldextSay", "oldextHint",
  ];
  const mkPopupNodes = () => {
    const n = {};
    for (const id of allPopupIds) n[id] = makeEl(id === "engine" || id === "send" || id === "quick" || id === "pagedl" || id === "rescan" || id === "allbtn" ? "button" : "div");
    for (const id of ["found", "empty", "down", "pickgroup", "site", "favicon", "recent",
                      "cards", "cardhint", "onevideo", "pagedoor", "pagelinks",
                      "pagelinksChecking", "token", "oldext"]) {
      n[id].hidden = true;
    }
    return n;
  };

  const savedEnv = {
    document: globalThis.document,
    browser: globalThis.browser,
    chrome: globalThis.chrome,
    fetch: globalThis.fetch,
    navigator: globalThis.navigator,
  };
  const installPopupEnv = ({ lang = "en-US", tabUrl = "https://example.com/watch",
                             media = [], mse = false, shapeHook = null,
                             sendErr = "", recent = [], pageLinks = [],
                             matchMap = null, sentMsgs = [] } = {}) => {
    const n = mkPopupNodes();
    const tabMsgs = [];
    let reloaded = false;
    setNavigator({ language: lang });
    globalThis.document = {
      getElementById: (id) => n[id] || null,
      createElement: (t) => makeEl(t),
      querySelector: () => null,
      documentElement: { lang: "" },
    };
    globalThis.fetch = async (url, opts = {}) => {
      if (url.endsWith("/match")) {
        const urls = (JSON.parse(opts.body || "{}").urls) || [];
        return {
          ok: true, status: 200,
          json: async () => ({
            matches: urls.map((u) => ({ url: u, extractor: matchMap && matchMap[u] ? matchMap[u] : null })),
          }),
        };
      }
      return { ok: false, status: 404, json: async () => ({}) };
    };
    globalThis.browser = undefined;
    globalThis.chrome = {
      storage: { local: { get: async () => ({ discoveredUrl: "", engineUrl: "http://127.0.0.1:8787" }) } },
      runtime: {
        getManifest: () => ({ version: "0.5.36" }),
        openOptionsPage: () => {},
        sendMessage: async (msg) => {
          sentMsgs.push(msg);
          if (msg.type === "engineState") {
            return { ok: true, hasToken: true, api: 2, version: "0.51.0", url: "http://127.0.0.1:8787" };
          }
          if (msg.type === "getMedia") return { items: media, poster: "", mse };
          if (msg.type === "rank") return { items: [], hidden: 0 };
          if (msg.type === "shape") {
            if (shapeHook) return shapeHook(msg);
            return null;
          }
          if (msg.type === "recentJobs") return { ok: true, jobs: recent };
          if (msg.type === "sendToEngine" || msg.type === "sendHandoff") {
            if (typeof sendErr === "function") return sendErr(msg);
            if (sendErr) return { ok: false, error: sendErr };
            return { ok: true, mode: msg.type === "sendHandoff" ? "handoff" : "job" };
          }
          return {};
        },
      },
      tabs: {
        query: async () => [{ id: 1, url: tabUrl }],
        create: () => {},
        sendMessage: async (_id, msg) => {
          tabMsgs.push(msg);
          if (msg.type === "pageLinks") return { links: pageLinks };
          if (msg.type === "rescan") return { ok: true };
          return {};
        },
      },
    };
    const origLocation = globalThis.location;
    globalThis.location = { reload: () => { reloaded = true; } };
    const run = () => new Function(i18nSrc + "\n" + popupSrc)();
    return {
      nodes: n, tabMsgs, sentMsgs, run,
      wasReloaded: () => reloaded,
      restoreLocation: () => { globalThis.location = origLocation; },
    };
  };

  try {
    // 3a. Collapsed single master row: hides #allbtn, uses single-video headline,
    //     puts quality summary on .sdetail line, keeps empty #onevideo hidden
    const masterMedia = [
      { url: "https://cdn/v/master.m3u8", foundAt: Date.now() - 100, mime: "application/vnd.apple.mpegurl", bytes: 0 },
      { url: "https://cdn/v/720p.m3u8", foundAt: Date.now() - 80, mime: "application/vnd.apple.mpegurl", bytes: 0 },
      { url: "https://cdn/v/480p.m3u8", foundAt: Date.now() - 90, mime: "application/vnd.apple.mpegurl", bytes: 0 },
      { url: "https://cdn/v/audio/eng.m3u8", foundAt: Date.now() - 70, mime: "audio/mp4", bytes: 0 },
    ];
    let env = installPopupEnv({ media: masterMedia, lang: "id-ID" });
    env.run();
    await settle();
    await settle();
    ok(env.nodes.allbtn.hidden === true, "EXT-04: #allbtn hides when INPUTS.length <= 1");
    ok(env.nodes.onevideo.hidden === true, "EXT-09: empty #onevideo stays hidden when size/frame/poster are absent");
    ok(env.nodes.headline.textContent === "Video ditemukan di halaman ini",
       "EXT-16: single collapsed master uses single-video headline");
    const masterRow = env.nodes.streams.children[0];
    ok(masterRow.children[0].children[1].textContent === "Semua kualitas",
       "EXT-08/16: collapsed master row label is localized 'Semua kualitas'");
    ok(masterRow.children[0].children[3] &&
       masterRow.children[0].children[3].className === "sdetail" &&
       /720p 480p/.test(masterRow.children[0].children[3].textContent) &&
       /1 audio/.test(masterRow.children[0].children[3].textContent),
       "EXT-16: collapsed master puts quality/audio summary on .sdetail without truncating");

    // Zero-checked disables #send/#quick and blocks send()
    const onlyCb = masterRow.children[0].children[0];
    onlyCb.checked = false;
    onlyCb.onchange();
    ok(env.nodes.send.disabled === true && env.nodes.quick.disabled === true,
       "EXT-04: zero checked disables both #send and #quick");
    ok(env.nodes.quick.textContent === "Pilih minimal satu stream",
       "EXT-04: #quick shows localized empty-selection hint");
    const beforeZeroSend = env.sentMsgs.filter((m) => m.type === "sendHandoff" || m.type === "sendToEngine").length;
    await env.nodes.send.onclick();
    await env.nodes.quick.onclick();
    const afterZeroSend = env.sentMsgs.filter((m) => m.type === "sendHandoff" || m.type === "sendToEngine").length;
    ok(afterZeroSend === beforeZeroSend, "EXT-04: zero-checked blocks send() on both doors");
    env.restoreLocation();

    // 3b. Card busy state & per-card aria-labels
    let releaseCard;
    const cardMedia = [
      { url: "https://cdn/a.mp4", foundAt: Date.now() - 60000, mime: "video/mp4", bytes: 4 * 1048576 },
      { url: "https://cdn/b.mp4", foundAt: Date.now() - 1000, mime: "video/mp4", bytes: 9 * 1048576 },
    ];
    env = installPopupEnv({
      media: cardMedia,
      sendErr: () => new Promise((r) => { releaseCard = r; }),
    });
    env.run();
    await settle();
    await settle();
    const c0dl = env.nodes.cards.children[0].children[1].children[1].children[0];
    const c0q = env.nodes.cards.children[0].children[1].children[1].children[1];
    const c1dl = env.nodes.cards.children[1].children[1].children[1].children[0];
    ok(/Download — Newest/.test(c0dl.getAttribute("aria-label") || "") &&
       /Quality — Newest/.test(c0q.getAttribute("aria-label") || ""),
       "EXT-10: card buttons expose per-card aria-labels");
    const pendingCard = c0dl.onclick();
    await settle();
    ok(c0dl.classList.contains("busy") && c0dl.disabled === true &&
       c0dl.textContent === "Sending…" && c0q.disabled === true && c1dl.disabled === true,
       "EXT-10/17: clicked card button shows busy/'Sending…' and disables sibling card buttons");
    releaseCard({ ok: false, error: "engine 500: boom" });
    await pendingCard;
    ok(!c0dl.classList.contains("busy") && c0dl.disabled === false &&
       c0dl.textContent === "Download" && c1dl.disabled === false,
       "EXT-10: failed card send restores button text and re-enables cards");
    env.restoreLocation();

    // 3c. sendPageUrl: Indonesian 401/offline plainSendError, recent refresh,
    //     page-link button Download -> Sent, and #pagedl disables #send/#quick
    env = installPopupEnv({
      lang: "id-ID",
      tabUrl: "https://www.facebook.com/reel/999",
      media: [{ url: "https://cdn/single.mp4", foundAt: Date.now(), mime: "video/mp4", bytes: 2048000 }],
      pageLinks: [{ url: "https://vimeo.com/7654321", text: "Video Vimeo" }],
      matchMap: { "https://vimeo.com/7654321": "vimeo", "https://www.facebook.com/reel/999": "facebook:reel" },
      sendErr: "the engine refused the token (401) — copy it in suravidl",
    });
    env.run();
    await settle();
    await settle();
    const plBtn = env.nodes.pagelinksList.children[0].children[1];
    ok(plBtn.textContent === "Unduh" && plBtn.title === "Unduh kualitas terbaik",
       "EXT-21/08: page-link button renamed to Download/Unduh with best-quality tooltip");
    ok(/Unduh — Video Vimeo/.test(plBtn.getAttribute("aria-label") || ""),
       "EXT-17: page-link button carries per-link aria-label");
    await plBtn.onclick();
    ok(/menolak token/.test(env.nodes.status.textContent) &&
       !/the engine refused/.test(env.nodes.status.textContent),
       "EXT-05: sendPageUrl 401 in ID uses localized plainSendError (no raw English)");
    env.restoreLocation();

    env = installPopupEnv({
      lang: "id-ID",
      tabUrl: "https://www.facebook.com/reel/999",
      media: [{ url: "https://cdn/single.mp4", foundAt: Date.now(), mime: "video/mp4", bytes: 2048000 }],
      sendErr: "cannot reach the engine at http://127.0.0.1:8787",
    });
    env.run();
    await settle();
    await settle();
    await env.nodes.pagedl.onclick();
    ok(env.nodes.engine.className.includes("down") &&
       /Tidak bisa menjangkau suravidl/.test(env.nodes.status.textContent),
       "EXT-05: sendPageUrl unreachable marks engine down and localizes error");
    env.restoreLocation();

    env = installPopupEnv({
      lang: "id-ID",
      tabUrl: "https://www.facebook.com/reel/999",
      media: [{ url: "https://cdn/single.mp4", foundAt: Date.now(), mime: "video/mp4", bytes: 2048000 }],
      pageLinks: [{ url: "https://vimeo.com/7654321", text: "Video Vimeo" }],
      matchMap: { "https://vimeo.com/7654321": "vimeo", "https://www.facebook.com/reel/999": "facebook:reel" },
    });
    env.run();
    await settle();
    await settle();
    const recBefore = env.sentMsgs.filter((m) => m.type === "recentJobs").length;
    const plBtnOk = env.nodes.pagelinksList.children[0].children[1];
    await plBtnOk.onclick();
    await settle();
    const recAfter = env.sentMsgs.filter((m) => m.type === "recentJobs").length;
    ok(plBtnOk.textContent === "Terkirim" && plBtnOk.disabled === true,
       "EXT-05: sent page-link button becomes disabled 'Terkirim'");
    ok(/mengunduh tautan itu/.test(env.nodes.status.textContent),
       "EXT-05: page-link status says it is downloading that link");
    ok(recAfter > recBefore, "EXT-05: sendPageUrl success refreshes recentJobs");
    await env.nodes.pagedl.onclick();
    ok(env.nodes.send.disabled === true && env.nodes.quick.disabled === true &&
       env.nodes.pagedl.disabled === true,
       "EXT-05: #pagedl success disables #send, #quick, and #pagedl cleanly");
    env.restoreLocation();

    // 3d. recentJobs error & interrupted rendering (EN + ID)
    env = installPopupEnv({
      lang: "id-ID",
      recent: [
        { id: "r1", title: "Private clip", url: "https://x.com/1", status: "error", note: "", error: "login required" },
        { id: "r2", title: "Dropped", url: "https://x.com/2", status: "interrupted", note: "", error: "network reset" },
        { id: "r3", title: "Halted", url: "https://x.com/3", status: "stopped", note: "", error: "" },
      ],
    });
    env.run();
    await settle();
    await settle();
    const recKids = env.nodes.recentList.children;
    ok(recKids.some((c) => c.className === "rnote" && /login required/.test(c.textContent)),
       "EXT-06: failed recent job renders trimmed error reason when note is empty");
    ok(recKids.some((c) => /st-interrupted/.test(c.className) && c.children[2].textContent === "Terputus"),
       "EXT-06: interrupted job renders st-interrupted and 'Terputus' (not 'Dijeda')");
    ok(recKids.some((c) => /st-stopped/.test(c.className) && c.children[2].textContent === "Berhenti"),
       "EXT-06: ID stopped job renders 'Berhenti'");
    ok(env.sentMsgs.filter((m) => m.type === "rank" || m.type === "shape").length === 0,
       "EXT-07: empty tab skips rank and shape calls");
    env.restoreLocation();

    // 3e. Instant popup paint before slow shape resolves + preserves open raw link
    let releaseShape;
    const slowMedia = [
      { url: "https://cdn/slow/master.m3u8", foundAt: Date.now() - 10, mime: "application/vnd.apple.mpegurl", bytes: 0 },
      { url: "https://cdn/slow/v.m3u8", foundAt: Date.now() - 5, mime: "application/vnd.apple.mpegurl", bytes: 0 },
    ];
    env = installPopupEnv({
      media: slowMedia,
      shapeHook: () => new Promise((r) => { releaseShape = r; }),
    });
    env.run();
    await settle();
    ok(env.nodes.found.hidden === false && env.nodes.streams.children.length >= 1,
       "EXT-07: popup paints #found before slow shape resolves");
    env.nodes.streams.children[0].children[1].onclick(); // open raw link
    ok(env.nodes.streams.children[0].children[2].hidden === false,
       "EXT-07: raw link opens before shape returns");
    releaseShape({
      items: [{
        url: "https://cdn/slow/master.m3u8",
        master: true,
        variants: [{ url: "https://cdn/slow/v.m3u8", res: "1920x1080" }],
        audio: [],
      }],
    });
    await settle();
    ok(env.nodes.streams.children[0].children[2].hidden === false,
       "EXT-07: shape re-render preserves open raw link state");
    ok(/1080p/.test(env.nodes.streams.children[0].children[0].children[3].textContent),
       "EXT-07/16: shape re-render fills in manifest resolution detail");
    env.restoreLocation();

    // 3f. #rescan sends {type:"rescan"} to the active tab before reloading
    env = installPopupEnv({ media: [] });
    env.run();
    await settle();
    await env.nodes.rescan.onclick();
    ok(env.tabMsgs.some((m) => m.type === "rescan") && env.wasReloaded(),
       "EXT-14: #rescan sends rescan message to tab then reloads");
    env.restoreLocation();
  } finally {
    globalThis.document = savedEnv.document;
    globalThis.browser = savedEnv.browser;
    globalThis.chrome = savedEnv.chrome;
    globalThis.fetch = savedEnv.fetch;
    setNavigator(savedEnv.navigator);
  }

  // 4. Firefox options.js shim + blank URL default + invalid URL + discoveredUrl reset
  //    + reveal aria-pressed/aria-label toggle + auto-check on load
  {
    const ffStore = { engineUrl: "", engineToken: "saved-tok", discoveredUrl: "http://127.0.0.1:8789" };
    const saved = {
      document: globalThis.document,
      browser: globalThis.browser,
      chrome: globalThis.chrome,
      fetch: globalThis.fetch,
      navigator: globalThis.navigator,
    };
    const mkOpt = (extra = {}) => ({
      value: "", textContent: "", className: "", hidden: false, type: "password",
      attrs: {}, onclick: null, onsubmit: null,
      addEventListener() {},
      setAttribute(k, v) { this.attrs[k] = String(v); },
      getAttribute(k) { return this.attrs[k]; },
      ...extra,
    });
    const optNodes = {
      ver: mkOpt(),
      engineUrl: mkOpt({ type: "text" }),
      engineToken: mkOpt({ type: "password" }),
      tokenWarn: mkOpt({ hidden: true }),
      reveal: mkOpt({ type: "button", textContent: "Show" }),
      engineForm: mkOpt(),
      save: mkOpt({ type: "button" }),
      msg: mkOpt({ className: "msg" }),
    };
    setNavigator({ language: "en-US" });
    globalThis.document = { getElementById: (id) => optNodes[id] || null };
    globalThis.chrome = {
      storage: { local: {
        get() { return undefined; }, // Firefox callback-only trap
        set() { return undefined; },
      } },
      runtime: { getManifest: () => ({ version: "0.5.36" }) },
    };
    globalThis.browser = {
      storage: { local: {
        get: async (d) => ({ ...d, ...ffStore }),
        set: async (o) => { Object.assign(ffStore, o); },
      } },
      runtime: { getManifest: () => ({ version: "0.5.36" }) },
    };
    globalThis.fetch = async (url) => {
      if (url.endsWith("/version")) {
        return { ok: true, status: 200, json: async () => ({ engine: "0.51.0" }) };
      }
      return { ok: false, status: 404, json: async () => ({}) };
    };
    try {
      new Function(i18nSrc + "\n" + optsJs)();
      await settle();
      await settle();
      ok(optNodes.engineUrl.value === "http://127.0.0.1:8787",
         "EXT-12: blank stored engineUrl defaults to http://127.0.0.1:8787");
      ok(/Connected to suravidl v0\.51\.0/.test(optNodes.msg.textContent),
         "EXT-12: options auto-checks connection on load when token exists");
      ok(optNodes.reveal.getAttribute("aria-pressed") === "false" &&
         optNodes.reveal.getAttribute("aria-label") === "Show the token",
         "EXT-17: reveal starts with aria-pressed=false and localized aria-label");
      optNodes.reveal.onclick();
      ok(optNodes.reveal.getAttribute("aria-pressed") === "true" &&
         optNodes.reveal.getAttribute("aria-label") === "Hide the token",
         "EXT-17: reveal toggles aria-pressed=true and 'Hide the token'");
      optNodes.engineUrl.value = "ftp://bad";
      await optNodes.save.onclick();
      ok(optNodes.msg.className.includes("bad") && /http:\/\//.test(optNodes.msg.textContent),
         "EXT-12: invalid URL scheme is rejected without saving");
      optNodes.engineUrl.value = "   ";
      await optNodes.save.onclick();
      ok(ffStore.engineUrl === "http://127.0.0.1:8787" && ffStore.discoveredUrl === "",
         "EXT-11/12: Firefox browser.storage Save normalizes blank URL and clears discoveredUrl");
    } finally {
      globalThis.document = saved.document;
      globalThis.browser = saved.browser;
      globalThis.chrome = saved.chrome;
      globalThis.fetch = saved.fetch;
      setNavigator(saved.navigator);
    }
  }

  // 5. background.js: Firefox browserAction menu error badge w/ tabId, MSE-only +
  //    tabPk cleanup, storage.onChanged resets RESOLVED, recentJobs includes error,
  //    and parallel port-ladder probes
  {
    const bStore = {
      engineToken: "tok",
      engineUrl: "http://127.0.0.1:8787",
      tabMse: { 42: Date.now() },
      tabPk: { 42: { pk: "k".repeat(20), at: Date.now() }, 43: { pk: "m".repeat(20), at: Date.now() } },
    };
    const bBadges = [];
    const bOnUpdated = [];
    const bOnRemoved = [];
    const bMenuClicks = [];
    const bStorageChanges = [];
    let bHealthMode = "down";
    let inFlightHealth = 0;
    let maxInFlightHealth = 0;
    const saved = {
      chrome: globalThis.chrome,
      browser: globalThis.browser,
      fetch: globalThis.fetch,
      navigator: globalThis.navigator,
    };
    setNavigator({ language: "id-ID" });
    const bMenusMade = [];
    globalThis.chrome = {
      browserAction: { setBadgeText: (arg) => bBadges.push(arg) },
      storage: {
        local: {
          get: (d, cb) => {
            const out = { ...d };
            for (const k of Object.keys(d)) if (k in bStore) out[k] = bStore[k];
            if (cb) { Promise.resolve().then(() => cb(out)); return undefined; }
            return Promise.resolve(out);
          },
          set: (o, cb) => {
            Object.assign(bStore, JSON.parse(JSON.stringify(o)));
            if (cb) Promise.resolve().then(cb);
          },
        },
        onChanged: { addListener: (fn) => bStorageChanges.push(fn) },
      },
      webRequest: {
        OnBeforeSendHeadersOptions: {},
        onBeforeRequest: { addListener() {} },
        onBeforeSendHeaders: { addListener() {} },
        onHeadersReceived: { addListener() {} },
        onBeforeRedirect: { addListener() {} },
      },
      tabs: {
        onUpdated: { addListener: (fn) => bOnUpdated.push(fn) },
        onRemoved: { addListener: (fn) => bOnRemoved.push(fn) },
      },
      runtime: {
        onMessage: { addListener: (fn) => { bStore._onMsg = fn; } },
        getManifest: () => ({ version: "0.5.36" }),
      },
    };
    globalThis.browser = {
      storage: {
        local: {
          get: async (d) => {
            const out = { ...d };
            for (const k of Object.keys(d)) if (k in bStore) out[k] = bStore[k];
            return out;
          },
          set: async (o) => { Object.assign(bStore, JSON.parse(JSON.stringify(o))); },
        },
        onChanged: { addListener: (fn) => bStorageChanges.push(fn) },
      },
      runtime: { getManifest: () => ({ version: "0.5.36" }) },
      menus: {
        removeAll: (cb) => { if (cb) cb(); },
        create: (p, cb) => { bMenusMade.push(p); if (cb) cb(); },
        onClicked: { addListener: (fn) => bMenuClicks.push(fn) },
      },
    };
    globalThis.fetch = async (url) => {
      if (url.endsWith("/health")) {
        inFlightHealth += 1;
        maxInFlightHealth = Math.max(maxInFlightHealth, inFlightHealth);
        await new Promise((r) => setTimeout(r, 15));
        inFlightHealth -= 1;
        if (bHealthMode === "down") throw new Error("ECONNREFUSED");
        if (bHealthMode === "8790") {
          if (url.includes(":8790")) {
            return { ok: true, status: 200, json: async () => ({ ok: true, version: "0.51.0", api: 2 }) };
          }
          throw new Error("ECONNREFUSED");
        }
        if (bHealthMode === "custom") {
          if (url.includes("http://127.0.0.1:9999")) {
            return { ok: true, status: 200, json: async () => ({ ok: true, version: "0.51.0", api: 2 }) };
          }
          throw new Error("ECONNREFUSED");
        }
      }
      if (url.endsWith("/jobs")) {
        return {
          ok: true, status: 200,
          json: async () => ({ jobs: [
            { id: "e1", title: "Bad", url: "https://ex/1", status: "error",
              created_at: "2026-10-10T01:00:00Z", note: "", error: "  HTTP  403\nforbidden  " },
          ] }),
        };
      }
      return { ok: false, status: 404, json: async () => ({}) };
    };
    try {
      new Function(src)();
      await settle();
      ok(bMenusMade.some((m) => m.title === "Unduh dengan suravidl"),
         "EXT-08: context menu title is localized to Indonesian");
      // MSE-only navigation cleanup clears tabMse and tabPk even when tabMedia is empty
      bOnUpdated[0](42, { url: "https://en.wikipedia.org/wiki/Cat" });
      await settle();
      ok(!(42 in bStore.tabMse) && !(42 in bStore.tabPk),
         "EXT-13: navigating MSE-only tab clears tabMse and tabPk");
      // tabs.onRemoved clears tabPk
      bOnRemoved[0](43);
      await settle();
      ok(!(43 in bStore.tabPk), "EXT-13: closing a tab clears tabPk");
      // menus.onClicked error badge uses browserAction with tabId
      bBadges.length = 0;
      await bMenuClicks[0]({ srcUrl: "https://cdn/fail.mp4" }, { id: 55, url: "https://site/p" });
      ok(bBadges.some((b) => b.tabId === 55 && b.text === "!"),
         "EXT-11: Firefox menus.onClicked error badge uses browserAction with tabId");
      // parallel port-ladder probe
      maxInFlightHealth = 0;
      bHealthMode = "down";
      const downSt = await new Promise((r) => bStore._onMsg({ type: "engineState" }, {}, r));
      ok(!downSt.ok && maxInFlightHealth >= 2,
         "EXT-07: fallback port-ladder probes run in parallel");
      // recentJobs trims and returns error field + storage.onChanged resets RESOLVED
      bHealthMode = "8790";
      const upSt = await new Promise((r) => bStore._onMsg({ type: "engineState" }, {}, r));
      ok(upSt.ok && upSt.url === "http://127.0.0.1:8790", "EXT-07: found engine on 8790");
      const rec = await new Promise((r) => bStore._onMsg({ type: "recentJobs" }, {}, r));
      ok(rec.ok && rec.jobs[0].error === "HTTP 403 forbidden",
         "EXT-06: recentJobs passes trimmed error field");
      bStore.engineUrl = "http://127.0.0.1:9999";
      bStore.discoveredUrl = "";
      bStorageChanges[0]({ engineUrl: { newValue: "http://127.0.0.1:9999" } }, "local");
      bHealthMode = "custom";
      const customSt = await new Promise((r) => bStore._onMsg({ type: "engineState" }, {}, r));
      ok(customSt.ok && customSt.url === "http://127.0.0.1:9999",
         "EXT-12: storage.onChanged resets RESOLVED and prefers newly configured URL");
    } finally {
      globalThis.chrome = saved.chrome;
      globalThis.browser = saved.browser;
      globalThis.fetch = saved.fetch;
      setNavigator(saved.navigator);
    }
  }

  // 6. pagefind.js: rescan round-trip and SPA URL change resets mseSaid
  {
    let pfListener = null;
    const pfSent = [];
    const curLoc = { href: "https://spa.example/watch?v=1" };
    const els = [{ tagName: "VIDEO", currentSrc: "blob:https://spa.example/1", src: "" }];
    const pfDoc = {
      querySelectorAll: (sel) => (sel.includes("video") ? els : []),
      documentElement: { node: true },
    };
    const pfApi = {
      runtime: {
        sendMessage: (m) => pfSent.push(m),
        onMessage: { addListener: (fn) => { pfListener = fn; } },
      },
      storage: { local: { get: () => Promise.resolve({ patterns: ["mp4"] }) } },
    };
    new Function("chrome", "browser", "document", "location", "performance",
      "MutationObserver", "URL", "setTimeout", "addEventListener", pageSrc)(
      pfApi, undefined, pfDoc, curLoc,
      { getEntriesByType: () => [] }, class { observe() {} }, URL,
      (fn) => setTimeout(fn, 0), () => {});
    await settle();
    ok(pfSent.filter((m) => m.type === "pageMse").length === 1,
       "EXT-13: initial SPA video reports pageMse once");
    curLoc.href = "https://spa.example/watch?v=2";
    let rescanReply = null;
    pfListener({ type: "rescan" }, {}, (r) => { rescanReply = r; });
    await settle();
    ok(rescanReply && rescanReply.ok === true, "EXT-14: pagefind answers {type:'rescan'}");
    ok(pfSent.filter((m) => m.type === "pageMse").length === 2,
       "EXT-13/14: rescan after SPA URL change resets mseSaid and re-reports MSE");
  }
}

// — Remaining extras: Stretch A (extLang + app sync), Stretch B/EXT-15 (focusApp),
//   EXT-18 (neutral page-door hint + JS-fed primary CTA), EXT-19 (honest badge +
//   pine/cream color), EXT-20 (non-web tab calm copy) —
{
  const popupHtml = readFileSync(join(here, "popup.html"), "utf8");
  const optsHtml = readFileSync(join(here, "options.html"), "utf8");
  const optsJs = readFileSync(join(here, "options.js"), "utf8");

  // EXT-18 static copy checks
  ok(!/friends-only or unlisted/i.test(popupHtml) &&
     popupHtml.includes("The app fetches this page directly — it uses your cookies if the page needs them."),
     "EXT-18: popup.html uses neutral page-door hint");
  ok(optsHtml.includes('<select id="extLang">') &&
     optsHtml.includes('value="auto"') && optsHtml.includes('value="en"') &&
     optsHtml.includes('value="id"') && optsHtml.includes("Follow the app"),
     "Stretch A: options.html includes Language selector (Follow the app / English / Bahasa Indonesia)");

  // EXT-19: honest deduplicated badge count + brand colors + safe feature detection
  // Stretch A/B: background appLanguage, focusApp, sendHandoff best-effort focus, menu rebuild
  {
    const exStore = { engineToken: "tok", engineUrl: "http://127.0.0.1:8787", extLang: "auto" };
    const exBadges = [];
    const exBgCalls = [];
    const exFgCalls = [];
    const exMenus = [];
    const exStorageListeners = [];
    const exListeners = { beforeRequest: [], headersReceived: [], onMsg: null };
    const exMenuClicks = [];
    let exSettingsLang = "id";
    let exFocusStatus = 200;
    let exFocusHits = 0;
    const saved = {
      chrome: globalThis.chrome,
      browser: globalThis.browser,
      fetch: globalThis.fetch,
      navigator: globalThis.navigator,
    };
    setNavigator({ language: "en-US" });
    globalThis.browser = undefined;
    globalThis.chrome = {
      action: {
        setBadgeText: (arg) => exBadges.push(arg),
        setBadgeBackgroundColor: (arg) => exBgCalls.push(arg),
        setBadgeTextColor: (arg) => exFgCalls.push(arg),
      },
      contextMenus: {
        removeAll: (cb) => { if (cb) cb(); },
        create: (p, cb) => { exMenus.push(p); if (cb) cb(); },
        onClicked: { addListener: (fn) => exMenuClicks.push(fn) },
      },
      storage: {
        local: {
          get: (d, cb) => {
            const out = { ...d };
            for (const k of Object.keys(d)) if (k in exStore) out[k] = exStore[k];
            if (cb) { Promise.resolve().then(() => cb(out)); return undefined; }
            return Promise.resolve(out);
          },
          set: (o, cb) => {
            Object.assign(exStore, JSON.parse(JSON.stringify(o)));
            if (cb) Promise.resolve().then(cb);
          },
        },
        onChanged: { addListener: (fn) => exStorageListeners.push(fn) },
      },
      webRequest: {
        OnBeforeSendHeadersOptions: {},
        onBeforeRequest: { addListener: (fn) => exListeners.beforeRequest.push(fn) },
        onBeforeSendHeaders: { addListener() {} },
        onHeadersReceived: { addListener: (fn) => exListeners.headersReceived.push(fn) },
        onBeforeRedirect: { addListener() {} },
      },
      tabs: {
        onUpdated: { addListener() {} },
        onRemoved: { addListener() {} },
      },
      runtime: {
        onMessage: { addListener: (fn) => { exListeners.onMsg = fn; } },
        getManifest: () => ({ version: "0.5.36" }),
      },
    };
    globalThis.fetch = async (url, opts = {}) => {
      if (url.endsWith("/health")) {
        return { ok: true, status: 200, json: async () => ({ ok: true, version: "0.51.0", api: 2 }) };
      }
      if (url.endsWith("/settings")) {
        return { ok: true, status: 200, json: async () => ({ language: exSettingsLang }) };
      }
      if (url.endsWith("/app/focus")) {
        exFocusHits += 1;
        if (exFocusStatus === "throw") throw new Error("ECONNREFUSED");
        return { ok: exFocusStatus >= 200 && exFocusStatus < 300, status: exFocusStatus, json: async () => ({ ok: true }) };
      }
      if (url.endsWith("/handoff")) {
        return { ok: true, status: 200, json: async () => ({ id: "h1" }) };
      }
      return { ok: false, status: 404, json: async () => ({}) };
    };
    try {
      new Function(src)();
      await settle();
      await settle();
      // Context menu auto-sync updated title from EN browser default to app's ID
      ok(exMenus[exMenus.length - 1] && exMenus[exMenus.length - 1].title === "Unduh dengan suravidl",
         "Stretch A: background menu syncs title to app /settings language (id)");
      // Switching extLang to explicit 'en' rebuilds menu without duplicating listener
      exStore.extLang = "en";
      exStorageListeners[0]({ extLang: { newValue: "en" } }, "local");
      await settle();
      await settle();
      ok(exMenus[exMenus.length - 1].title === "Download with suravidl" && exMenuClicks.length === 1,
         "Stretch A: extLang change updates context menu title without duplicate listeners");

      // appLanguage message
      exSettingsLang = "id";
      const al = await new Promise((r) => exListeners.onMsg({ type: "appLanguage" }, {}, r));
      ok(al && al.ok && al.lang === "id", "Stretch A: appLanguage returns app settings language");

      // focusApp: 200 -> ok:true, 501 -> ok:false, network error -> ok:false (never throws)
      exFocusStatus = 200;
      const fOk = await new Promise((r) => exListeners.onMsg({ type: "focusApp" }, {}, r));
      ok(fOk && fOk.ok === true, "EXT-15: focusApp returns {ok:true} on 2xx");
      exFocusStatus = 501;
      const f501 = await new Promise((r) => exListeners.onMsg({ type: "focusApp" }, {}, r));
      ok(f501 && f501.ok === false, "EXT-15: focusApp returns {ok:false} on 501 headless");
      exFocusStatus = "throw";
      const fErr = await new Promise((r) => exListeners.onMsg({ type: "focusApp" }, {}, r));
      ok(fErr && fErr.ok === false, "EXT-15: focusApp returns {ok:false} on unreachable without throwing");

      // sendHandoff triggers best-effort POST /app/focus and ignores 501
      const beforeFocus = exFocusHits;
      exFocusStatus = 501;
      const ho = await new Promise((r) => exListeners.onMsg(
        { type: "sendHandoff", url: "https://cdn/v.mp4", urls: [], tabUrl: "https://video.example/", tabId: 1 },
        {}, r));
      await settle();
      ok(ho && ho.ok === true && exFocusHits === beforeFocus + 1,
         "EXT-15: sendHandoff fires best-effort /app/focus and ignores 501");

      // EXT-19: single HLS master + variants + audio + segments + init counts as 1
      exBadges.length = 0;
      const emitReq = (tabId, url) => exListeners.beforeRequest[0]({ tabId, type: "xmlhttprequest", url });
      emitReq(91, "https://hls.example/show/master.m3u8");
      emitReq(91, "https://hls.example/show/1080p.m3u8");
      emitReq(91, "https://hls.example/show/720p.m3u8");
      emitReq(91, "https://hls.example/show/480p.m3u8");
      emitReq(91, "https://hls.example/audio/eng.m3u8");
      emitReq(91, "https://hls.example/show/seg-1.ts");
      emitReq(91, "https://hls.example/show/seg-2.ts");
      emitReq(91, "https://hls.example/vid/avc1/abcdefghijklm.mp4");
      await settle();
      const b91 = exBadges.filter((b) => b.tabId === 91).pop();
      ok(b91 && b91.text === "1",
         "EXT-19: single HLS master + variants + audio + segments + init badges '1' (got " + (b91 && b91.text) + ")");
      ok(exBgCalls.length >= 1 && exBgCalls[0].color === "#14493C",
         "EXT-19: badge background color uses pine #14493C");
      ok(exFgCalls.length >= 1 && exFgCalls[0].color === "#F2E9D8",
         "EXT-19: badge text color uses cream #F2E9D8");

      // Two separate videos badge as '2'
      emitReq(92, "https://a.example/one/master.m3u8");
      emitReq(92, "https://b.example/two/master.m3u8");
      await settle();
      const b92 = exBadges.filter((b) => b.tabId === 92).pop();
      ok(b92 && b92.text === "2",
         "EXT-19: two separate videos badge '2' (got " + (b92 && b92.text) + ")");
    } finally {
      globalThis.chrome = saved.chrome;
      globalThis.browser = saved.browser;
      globalThis.fetch = saved.fetch;
      setNavigator(saved.navigator);
    }
  }

  // Stretch A: Options extLang persists on change, applies immediately, Save does not wipe it
  {
    const oStore = { engineUrl: "http://127.0.0.1:8787", engineToken: "tok", extLang: "auto" };
    const saved = {
      document: globalThis.document,
      browser: globalThis.browser,
      chrome: globalThis.chrome,
      fetch: globalThis.fetch,
      navigator: globalThis.navigator,
    };
    const mk = (extra = {}) => ({
      value: "", textContent: "", className: "", hidden: false, type: "text",
      dataset: {}, attrs: {}, onclick: null, onchange: null, onsubmit: null,
      addEventListener() {},
      setAttribute(k, v) { this.attrs[k] = String(v); },
      getAttribute(k) { return this.attrs[k]; },
      ...extra,
    });
    const langLabel = mk({ dataset: { i18n: "Language" }, textContent: "Language" });
    const oNodes = {
      ver: mk(),
      engineUrl: mk(),
      engineToken: mk({ type: "password" }),
      tokenWarn: mk({ hidden: true }),
      reveal: mk({ type: "button", textContent: "Show" }),
      extLang: mk({ type: "select", value: "auto" }),
      engineForm: mk(),
      save: mk({ type: "button" }),
      msg: mk({ className: "msg" }),
    };
    setNavigator({ language: "en-US" });
    globalThis.browser = undefined;
    globalThis.document = {
      documentElement: { lang: "en" },
      getElementById: (id) => oNodes[id] || null,
      querySelectorAll: (sel) => (sel === "[data-i18n]" ? [langLabel] : []),
    };
    globalThis.chrome = {
      storage: { local: {
        get: async (d) => ({ ...d, ...oStore }),
        set: async (o) => { Object.assign(oStore, o); },
      } },
      runtime: {
        getManifest: () => ({ version: "0.5.36" }),
        sendMessage: async (m) => (m.type === "appLanguage" ? { ok: true, lang: "id" } : {}),
      },
    };
    globalThis.fetch = async (url) => {
      if (url.endsWith("/version")) return { ok: true, status: 200, json: async () => ({ engine: "0.51.0" }) };
      return { ok: false, status: 404, json: async () => ({}) };
    };
    try {
      new Function(i18nSrc + "\n" + optsJs)();
      await settle();
      await settle();
      // auto synced to app's 'id'
      ok(langLabel.textContent === "Bahasa" && oNodes.reveal.textContent === "Tampilkan",
         "Stretch A: options 'auto' follows app language ('id')");
      // explicit 'en' wins even though app says 'id'
      oNodes.extLang.value = "en";
      await oNodes.extLang.onchange();
      ok(oStore.extLang === "en" && langLabel.textContent === "Language" && oNodes.reveal.textContent === "Show",
         "Stretch A: explicit extLang='en' persists and applies immediately over app 'id'");
      // Save must not wipe extLang
      await oNodes.save.onclick();
      ok(oStore.extLang === "en", "Stretch A: Save does not wipe extLang");
    } finally {
      globalThis.document = saved.document;
      globalThis.browser = saved.browser;
      globalThis.chrome = saved.chrome;
      globalThis.fetch = saved.fetch;
      setNavigator(saved.navigator);
    }
  }

  // EXT-18 (JS-fed CTA), EXT-20 (non-web tab calm copy + precedence), Stretch A popup repaint
  {
    const saved = {
      document: globalThis.document,
      browser: globalThis.browser,
      chrome: globalThis.chrome,
      fetch: globalThis.fetch,
      navigator: globalThis.navigator,
    };
    const mkP = (tag = "div") => ({
      tagName: tag, className: "", textContent: "", hidden: false, disabled: false,
      title: "", dataset: {}, attrs: {}, children: [], onclick: null,
      setAttribute(k, v) { this.attrs[k] = String(v); },
      getAttribute(k) { return this.attrs[k]; },
      append(...cs) { this.children.push(...cs); },
    });
    const runPopupCase = async ({ navLang = "en-US", extLang = "auto", appLang = "",
                                  tabUrl = "https://youtube.com/watch?v=abc",
                                  mse = false, engineOk = true, hasToken = true } = {}) => {
      const pNodes = {};
      for (const id of ["engine", "engineText", "found", "site", "favicon", "hostline",
                        "headline", "subline", "pickgroup", "streams", "foldline", "cards",
                        "cardhint", "onevideo", "onethumb", "onemeta", "send", "empty",
                        "down", "retry", "rescan", "quick", "status", "optsLink", "ver",
                        "allbtn", "recent", "recentList", "pagedoor", "pagedl",
                        "pagelinks", "pagelinksChecking", "pagelinksList", "emptyHead",
                        "emptySub", "token", "tokenOpts", "oldext", "oldextHead",
                        "oldextSay", "oldextHint"]) {
        pNodes[id] = mkP(id === "pagedl" || id === "rescan" || id === "engine" ? "button" : "div");
      }
      for (const id of ["found", "empty", "down", "pagedoor", "pagelinks", "token", "oldext", "recent"]) {
        pNodes[id].hidden = true;
      }
      setNavigator({ language: navLang });
      globalThis.browser = undefined;
      globalThis.document = {
        documentElement: { lang: "en" },
        getElementById: (id) => pNodes[id] || null,
        createElement: (t) => mkP(t),
        querySelector: () => null,
        querySelectorAll: () => [],
      };
      globalThis.fetch = async () => ({ ok: false, status: 404, json: async () => ({}) });
      globalThis.chrome = {
        storage: { local: { get: async (d) => ({ ...d, extLang }) } },
        runtime: {
          getManifest: () => ({ version: "0.5.36" }),
          openOptionsPage: () => {},
          sendMessage: async (m) => {
            if (m.type === "engineState") {
              return engineOk
                ? { ok: true, hasToken, api: 2, version: "0.51.0", url: "http://127.0.0.1:8787" }
                : { ok: false, hasToken };
            }
            if (m.type === "appLanguage") {
              return appLang ? { ok: true, lang: appLang } : { ok: false, lang: "" };
            }
            if (m.type === "getMedia") return { items: [], poster: "", mse };
            if (m.type === "recentJobs") return { ok: true, jobs: [] };
            return {};
          },
        },
        tabs: { query: async () => [{ id: 1, url: tabUrl }], sendMessage: async () => ({ links: [] }) },
      };
      new Function(i18nSrc + "\n" + popupSrc)();
      await settle();
      await settle();
      return pNodes;
    };
    try {
      const jsFed = await runPopupCase({ tabUrl: "https://youtube.com/watch?v=1", mse: true });
      ok(jsFed.pagedl.className === "send",
         "EXT-18: JS-fed/MSE-empty page promotes #pagedl to primary .send CTA");
      const normalEmpty = await runPopupCase({ tabUrl: "https://example.com/blog", mse: false });
      ok(normalEmpty.pagedl.className === "ghost wide",
         "EXT-18: non-MSE empty page keeps #pagedl as quiet .ghost wide");

      const nonWebEn = await runPopupCase({ tabUrl: "chrome://extensions", navLang: "en-US" });
      ok(nonWebEn.empty.hidden === false && nonWebEn.rescan.hidden === true &&
         nonWebEn.emptySub.hidden === true && nonWebEn.pagedoor.hidden === true &&
         nonWebEn.emptyHead.textContent === "Open a webpage with a video to detect it here.",
         "EXT-20: chrome:// tab shows calm EN copy with #rescan/#pagedoor hidden");
      const nonWebId = await runPopupCase({ tabUrl: "about:blank", navLang: "id-ID" });
      ok(nonWebId.emptyHead.textContent === "Buka halaman web yang memutar video untuk mendeteksinya di sini." &&
         nonWebId.rescan.hidden === true,
         "EXT-20: about:blank tab shows calm ID copy");
      const nonWebDown = await runPopupCase({ tabUrl: "chrome://settings", engineOk: false });
      ok(nonWebDown.down.hidden === false && nonWebDown.empty.hidden === true,
         "EXT-20: engine-down takes precedence over non-web tab");
      const nonWebTok = await runPopupCase({ tabUrl: "edge://settings", hasToken: false });
      ok(nonWebTok.token.hidden === false && nonWebTok.empty.hidden === true,
         "EXT-20: missing token takes precedence over non-web tab");
      const popupAutoSync = await runPopupCase({ tabUrl: "about:blank", navLang: "en-US", extLang: "auto", appLang: "id" });
      ok(popupAutoSync.emptyHead.textContent === "Buka halaman web yang memutar video untuk mendeteksinya di sini." &&
         popupAutoSync.engineText.textContent === "mesin siap",
         "Stretch A: popup repaints static + dynamic strings when appLanguage resolves after first paint");
    } finally {
      globalThis.document = saved.document;
      globalThis.browser = saved.browser;
      globalThis.chrome = saved.chrome;
      globalThis.fetch = saved.fetch;
      setNavigator(saved.navigator);
    }
  }
}

if (failures.length) {
  console.error("extension runtime: FAILED");
  for (const f of failures) console.error(" - " + f);
  process.exit(1);
}
console.log("extension runtime: all checks passed");
