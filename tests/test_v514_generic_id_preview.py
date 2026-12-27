"""Android generic %(id)s hash fix + live filename preview in Settings -> Media."""
from __future__ import annotations

import functools
import http.server
import json
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path
from types import SimpleNamespace

from fastapi.testclient import TestClient

from suravidl_engine import api, download_opts, extract, job_runner, names
from suravidl_engine.jobs import JobManager
from suravidl_engine.ytdlp_adapter import ShortIdPP

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures"
WEB = ROOT / "src" / "suravidl_engine" / "web"
APP = (WEB / "app.js").read_text(encoding="utf-8")
HTML = (WEB / "index.html").read_text(encoding="utf-8")
CSS = (WEB / "style.css").read_text(encoding="utf-8")

AUTH = {"Authorization": "Bearer t"}


class _QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


def _serve(directory: Path):
    handler = functools.partial(_QuietHandler, directory=str(directory))
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}"


def _wait_job(client: TestClient, job_id: str, timeout: float = 30.0) -> dict:
    deadline = time.time() + timeout
    last = {}
    while time.time() < deadline:
        last = client.get(f"/jobs/{job_id}", headers=AUTH).json()
        if last.get("status") in ("completed", "error"):
            return last
        time.sleep(0.15)
    raise AssertionError(f"job {job_id} timed out: {last}")


def _strings_id() -> dict[str, str]:
    m = re.search(r"const STRINGS = \{ en: \{\}, id: \{(.*?)\n\} \};", APP, re.S)
    assert m, "STRINGS block shape changed"
    return json.loads("{" + m.group(1) + "}")


# -- Part 1: generic_url_id + ShortIdPP unit tests ---------------------------

def test_generic_url_id_canonicalizes_and_hashes():
    u1 = "https://CDN.Example.COM/v1/video.mp4?token=abc&e=123#frag"
    u2 = "https://cdn.example.com/v1/video.mp4?token=xyz"
    u3 = "https://cdn.example.com/v2/video.mp4?token=abc"
    u_port = "http://127.0.0.1:8080/hls/index.m3u8"

    h1 = download_opts.generic_url_id(u1)
    assert re.fullmatch(r"[0-9a-f]{12}", h1)
    assert h1 == download_opts.generic_url_id(u2)
    assert h1 != download_opts.generic_url_id(u3)
    assert re.fullmatch(r"[0-9a-f]{12}", download_opts.generic_url_id(u_port))
    assert download_opts.generic_url_id("") == ""
    assert download_opts.generic_url_id("not-a-url") == ""
    assert download_opts.generic_url_id("/relative/path.mp4") == ""


def _fake_ydl(params=None):
    return SimpleNamespace(
        params=params or {},
        to_console_title=lambda *a, **k: None,
        evaluate_outtmpl=lambda *a, **k: "",
        to_screen=lambda *a, **k: None,
    )


def test_short_id_pp_generic_vs_site_and_source_url():
    pp = ShortIdPP()
    pp._downloader = _fake_ydl()

    # Non-Generic extractor stays verbatim
    yt = {"id": "dQw4w9WgXcQ", "extractor_key": "Youtube",
          "webpage_url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ"}
    _, out = pp.run(yt)
    assert out["id"] == "dQw4w9WgXcQ"
    assert "__sv_short_id_done" not in out

    # Generic with compact id hashes webpage_url and marks done (idempotent)
    url = "https://cdn.example.com/a/index.m3u8?token=one"
    expected = download_opts.generic_url_id(url)
    gen = {"id": "index", "extractor_key": "Generic", "webpage_url": url}
    _, out = pp.run(gen)
    assert out["id"] == expected
    assert out["__sv_short_id_done"] is True
    # Running a second time does not re-hash
    _, out2 = pp.run(out)
    assert out2["id"] == expected

    # File literally named like a 12-hex string still hashes on first pass
    hex_file = {"id": "a1b2c3d4e5f6", "extractor_key": "Generic",
                "webpage_url": "https://cdn.example.com/a1b2c3d4e5f6.mp4"}
    _, out_hex = pp.run(hex_file)
    assert out_hex["id"] == download_opts.generic_url_id(
        "https://cdn.example.com/a1b2c3d4e5f6.mp4")

    # __sv_source_url overrides ephemeral loopback proxy URL
    real_url = "https://origin.example.com/secret/master.m3u8?sig=999"
    pp_proxy = ShortIdPP()
    pp_proxy._downloader = _fake_ydl({"__sv_source_url": real_url})
    proxied = {"id": "master", "extractor_key": "Generic",
               "webpage_url": "http://127.0.0.1:54321/master.m3u8"}
    _, out_proxy = pp_proxy.run(proxied)
    assert out_proxy["id"] == download_opts.generic_url_id(real_url)
    assert out_proxy["id"] != download_opts.generic_url_id(proxied["webpage_url"])

    # No URL available -> gracefully keeps short_id(id)
    bare = {"id": "tiny", "extractor_key": "Generic"}
    _, out_bare = pp.run(bare)
    assert out_bare["id"] == "tiny"

    # Non-compact Generic id keeps existing short_id() path verbatim
    sludge_id = "master.m3u8?token=abc-182.253.116"
    sludge = {"id": sludge_id, "extractor_key": "Generic", "webpage_url": url}
    _, out_sludge = pp.run(sludge)
    assert out_sludge["id"] == download_opts.short_id(sludge_id)


def test_an_opaque_direct_link_names_the_site_not_the_extractor():
    token = "AQNenhI7M4vPbmsy9QwErTyUiOp"
    info = {"title": token, "id": token, "extractor_key": "Generic",
            "webpage_url": f"https://www.cdn.example.com/files/{token}.mp4"}
    assert names.looks_opaque(token, token) is True
    assert names.fallback_title(info, 100) == "cdn.example.com"
    names.title_filter(100)(info)
    assert info["title"] == "cdn.example.com"
    assert "Generic" not in info["title"]
    # nothing but the extractor's internal name -> the neutral fallback
    assert names.fallback_title(
        {"title": token, "extractor_key": "Generic"}, 100) == "video"


def test_build_execute_opts_sets_source_url(tmp_path):
    mgr = JobManager(download_dir=tmp_path / "dl", db_path=None)
    job = {"id": "j1", "url": "https://cdn.example.com/live/master.m3u8?tok=1"}
    opts, _ = job_runner.build_execute_opts(
        mgr, job, tmp_path / "dl", None, None, lambda d: None
    )
    assert opts["__sv_source_url"] == job["url"]


# -- Part 1: end-to-end fixtures ---------------------------------------------

def test_generic_direct_media_end_to_end(tmp_path):
    media_root = tmp_path / "srv"
    (media_root / "hls").mkdir(parents=True)
    (media_root / "v1").mkdir()
    (media_root / "v2").mkdir()
    shutil.copy(FIXTURES / "tiny.mp4", media_root / "tiny.mp4")
    shutil.copy(FIXTURES / "tiny.mp4", media_root / "Summer_Vacation_2026.mp4")
    shutil.copy(FIXTURES / "tiny.mp4", media_root / "v1" / "video.mp4")
    shutil.copy(FIXTURES / "tiny2.mp4", media_root / "v2" / "video.mp4")
    for name in ("index.m3u8", "seg1.ts", "seg2.ts"):
        shutil.copy(FIXTURES / "hls" / name, media_root / "hls" / name)

    srv, base = _serve(media_root)
    try:
        # 1. Confirm extractor_key == "Generic" is present at pre_process time
        seen = []

        class _SpyPP(ShortIdPP):
            def run(self, info):
                seen.append((info.get("extractor_key"), info.get("id")))
                return super().run(info)

        import yt_dlp

        probe_url = f"{base}/tiny.mp4"
        with yt_dlp.YoutubeDL(
            {"outtmpl": str(tmp_path / "spy" / "%(title).100B [%(id)s].%(ext)s"),
             "quiet": True},
        ) as ydl:
            ydl.add_post_processor(_SpyPP(), when="pre_process")
            ydl.extract_info(probe_url, download=False)
        assert seen and seen[0][0] == "Generic", seen

        app = api.create_app(
            download_dir=tmp_path / "dl",
            auth_token="t",
            db_path=tmp_path / "jobs.db",
        )
        c = TestClient(app)

        # 2. /tiny.mp4 -> tiny [<12-hex>].mp4 (not [tiny])
        tiny_url = f"{base}/tiny.mp4"
        tiny_id = download_opts.generic_url_id(tiny_url)
        j_tiny = _wait_job(c, c.post("/jobs", headers=AUTH, json={"url": tiny_url}).json()["id"])
        assert j_tiny["status"] == "completed", j_tiny
        assert j_tiny["video_id"] == tiny_id
        assert Path(j_tiny["filepath"]).name == f"tiny [{tiny_id}].mp4"

        # 3. /hls/index.m3u8 -> index [<12-hex>].mp4
        hls_url = f"{base}/hls/index.m3u8"
        hls_id = download_opts.generic_url_id(hls_url)
        j_hls = _wait_job(c, c.post("/jobs", headers=AUTH, json={"url": hls_url}).json()["id"])
        assert j_hls["status"] == "completed", j_hls
        assert j_hls["video_id"] == hls_id
        assert Path(j_hls["filepath"]).name == f"index [{hls_id}].mp4"

        # 4. /v1/video.mp4 and /v2/video.mp4 both complete with distinct ids/files
        v1_url = f"{base}/v1/video.mp4"
        v2_url = f"{base}/v2/video.mp4"
        v1_id = download_opts.generic_url_id(v1_url)
        v2_id = download_opts.generic_url_id(v2_url)
        assert v1_id != v2_id
        j_v1 = _wait_job(c, c.post("/jobs", headers=AUTH, json={"url": v1_url}).json()["id"])
        j_v2 = _wait_job(c, c.post("/jobs", headers=AUTH, json={"url": v2_url}).json()["id"])
        assert j_v1["status"] == "completed", j_v1
        assert j_v2["status"] == "completed", j_v2
        assert j_v1["video_id"] == v1_id
        assert j_v2["video_id"] == v2_id
        assert Path(j_v1["filepath"]).name == f"video [{v1_id}].mp4"
        assert Path(j_v2["filepath"]).name == f"video [{v2_id}].mp4"
        assert Path(j_v1["filepath"]).exists() and Path(j_v2["filepath"]).exists()

        # 5. Same URL with rotating ?token= -> same id & duplicate-skip fires
        tok1 = f"{base}/v1/video.mp4?token=alpha111"
        tok2 = f"{base}/v1/video.mp4?token=beta222"
        assert download_opts.generic_url_id(tok1) == v1_id
        assert download_opts.generic_url_id(tok2) == v1_id
        j_dup = _wait_job(c, c.post("/jobs", headers=AUTH, json={"url": tok2}).json()["id"])
        assert j_dup["status"] == "completed", j_dup
        assert j_dup["video_id"] == v1_id
        assert "already in the library" in (j_dup.get("note") or "") or j_dup.get("skipped") is True

        # 6. Readable 20-char filename keeps its title (no Generic - YYYY-MM-DD rewrite)
        sum_url = f"{base}/Summer_Vacation_2026.mp4"
        sum_id = download_opts.generic_url_id(sum_url)
        j_sum = _wait_job(c, c.post("/jobs", headers=AUTH, json={"url": sum_url}).json()["id"])
        assert j_sum["status"] == "completed", j_sum
        assert "Generic -" not in Path(j_sum["filepath"]).name
        assert Path(j_sum["filepath"]).name == f"Summer_Vacation_2026 [{sum_id}].mp4"

        # 7. Obfuscated-HLS-style loopback job uses __sv_source_url (job["url"]), not proxy port
        real_src = "https://stream.example.org/drama/ep01/master.m3u8?sig=rotate"
        proxy_url = f"{base}/hls/index.m3u8"
        dl_dir = tmp_path / "proxy_dl"
        dl_dir.mkdir()
        opts = {
            "outtmpl": str(dl_dir / "%(title).100B [%(id)s].%(ext)s"),
            "__sv_source_url": real_src,
            "quiet": True,
        }
        info = extract.extract_info(opts, proxy_url, download=True)
        expected_proxy_id = download_opts.generic_url_id(real_src)
        assert info["id"] == expected_proxy_id
        assert (dl_dir / f"index [{expected_proxy_id}].mp4").exists()
    finally:
        srv.shutdown()


# -- Part 2: copy, HTML/CSS contract, and Node state machine -----------------

def test_copy_and_i18n_pairs():
    d = _strings_id()
    en_id_row = (
        "the site's own id (or a short hash for direct links) — "
        "what keeps two videos with the same title apart"
    )
    assert f'["%(id)s", "{en_id_row}"]' in APP
    assert en_id_row in d
    assert "hash pendek" in d[en_id_row]

    required_keys = [
        "Preview:",
        "If two videos share this name, the id is added before the extension.",
        "Not in the sample: {fields} — filled only when the site provides it.",
        "Cannot be empty — Save will reject a blank template.",
        "Must contain %(ext)s for the file extension.",
        "Template is too long (max 200 characters).",
        "Use '/' for folders, not '\\'.",
        "Must be a relative path — remove the leading '/'.",
        "Folder segments cannot be empty, '..', or a drive letter.",
    ]
    missing = [k for k in required_keys if k not in d]
    assert not missing, missing
    for k in required_keys:
        assert set(re.findall(r"\{[^}]*\}", k)) == set(re.findall(r"\{[^}]*\}", d[k])), k


def test_preview_markup_css_and_wiring():
    tpl_idx = HTML.index('id="setTemplate"')
    prev_idx = HTML.index('id="tplPreview"')
    hint_idx = HTML.index('data-i18n="must contain %(ext)s · example: "')
    help_idx = HTML.index('id="tplHelpBox"')
    assert tpl_idx < prev_idx < hint_idx < help_idx

    assert 'aria-describedby="tplPreview"' in HTML
    assert 'role="status"' in HTML
    assert 'aria-live="polite"' in HTML
    assert 'aria-atomic="true"' in HTML
    assert 'data-i18n="Preview:"' in HTML
    assert 'id="tplPreviewOut"' in HTML
    assert 'id="tplPreviewNote"' in HTML

    for cls in (".tpl-preview", ".tpl-preview-lbl", ".tpl-preview-out",
                ".tpl-preview-note", ".tpl-preview.is-bad", ".tpl-preview.is-warn"):
        assert cls in CSS, cls

    assert 'tpl.addEventListener("input", renderTemplatePreview)' in APP
    assert '["setNameLength", "setSubfolders", "setContainer"]' in APP
    assert "renderTemplatePreview();" in APP.split("async function loadSettings()")[1].split("} catch")[0]
    assert "renderTemplatePreview()" in APP.split("function relabelUI()")[1].split("const fm =")[0]


def test_preview_state_machine_and_dom_in_node():
    start = APP.index("const TPL_DEFAULT =")
    end = APP.index("function renderTemplatePreview()")
    pure_src = APP[start:end]

    dom_end = APP.index('{\n  const tpl = $("setTemplate");')
    render_src = APP[end:dom_end]

    script = r"""
const assert = require("node:assert/strict");
""" + pure_src + r"""

// 1. Default + standard (100B)
let r = previewFilename(TPL_DEFAULT, "standard", "off", "auto");
assert.equal(r.ok, true);
assert.equal(r.state, "ok");
assert.equal(r.hasId, true);
assert.deepEqual(r.unknown, []);
assert.equal(r.noteKey, "");
assert.ok(r.preview.endsWith(" [dQw4w9WgXcQ].mp4"), r.preview);
assert.ok(Buffer.byteLength(r.preview.replace(/ \[dQw4w9WgXcQ\]\.mp4$/, ""), "utf8") <= 100);

// 2. Default + short (60B)
let rShort = previewFilename(TPL_DEFAULT, "short", "off", "auto");
assert.equal(rShort.ok, true);
assert.ok(rShort.preview.length < r.preview.length);
assert.ok(Buffer.byteLength(rShort.preview.replace(/ \[dQw4w9WgXcQ\]\.mp4$/, ""), "utf8") <= 60);

// 3. Default + long (180B) and none (0) show full 122-byte title
let rLong = previewFilename(TPL_DEFAULT, "long", "off", "auto");
let rNone = previewFilename(TPL_DEFAULT, "none", "off", "auto");
assert.equal(rLong.preview, TPL_SAMPLE.title + " [dQw4w9WgXcQ].mp4");
assert.equal(rNone.preview, TPL_SAMPLE.title + " [dQw4w9WgXcQ].mp4");
assert.ok(rLong.preview.length > r.preview.length);

// 4. Custom without %(id)s -> ok + id-collision note
let rNoId = previewFilename("%(uploader)s - %(title).40s.%(ext)s", "standard", "off", "auto");
assert.equal(rNoId.ok, true);
assert.equal(rNoId.state, "ok");
assert.equal(rNoId.hasId, false);
assert.equal(rNoId.preview, "Baker Studio - How to make crusty sourdough bread at ho.mp4");
assert.equal(rNoId.noteKey, "If two videos share this name, the id is added before the extension.");

// 5. Subfolders: site & playlist + relative folder
let rSite = previewFilename("channel/%(title).40s [%(id)s].%(ext)s", "standard", "site", "auto");
assert.equal(rSite.preview, "youtube.com/channel/How to make crusty sourdough bread at ho [dQw4w9WgXcQ].mp4");
let rPl = previewFilename(TPL_DEFAULT, "short", "playlist", "auto");
assert.ok(rPl.preview.startsWith("Baking Basics/"), rPl.preview);

// 6. Container overrides extension
let rMkv = previewFilename(TPL_DEFAULT, "standard", "off", "mkv");
assert.ok(rMkv.preview.endsWith(".mkv"), rMkv.preview);

// 7. Unknown yt-dlp token -> warn, verbatim token kept, deduped
let rUnk = previewFilename("%(album)s - %(album)s - %(title).20s [%(id)s].%(ext)s", "standard", "off", "auto");
assert.equal(rUnk.ok, true);
assert.equal(rUnk.state, "warn");
assert.deepEqual(rUnk.unknown, ["album"]);
assert.ok(rUnk.preview.startsWith("%(album)s - %(album)s - "));
assert.deepEqual(rUnk.noteVars, { fields: "%(album)s" });

// 8. Escaped %% literal
let rPct = previewFilename("100%% %(title).10s [%(id)s].%(ext)s", "standard", "off", "auto");
assert.equal(rPct.ok, true);
assert.ok(rPct.preview.startsWith("100% "), rPct.preview);

// 9. Validation errors mirror download_opts.validate_template
for (const [badTpl, expectedKey] of [
  ["", "Cannot be empty — Save will reject a blank template."],
  ["   ", "Cannot be empty — Save will reject a blank template."],
  ["a".repeat(200) + ".%(ext)s", "Template is too long (max 200 characters)."],
  ["a\\b.%(ext)s", "Use '/' for folders, not '\\'."],
  ["a\0b.%(ext)s", "Use '/' for folders, not '\\'."],
  ["/abs/%(title)s.%(ext)s", "Must be a relative path — remove the leading '/'."],
  ["../%(title)s.%(ext)s", "Folder segments cannot be empty, '..', or a drive letter."],
  ["a//%(title)s.%(ext)s", "Folder segments cannot be empty, '..', or a drive letter."],
  ["./%(title)s.%(ext)s", "Folder segments cannot be empty, '..', or a drive letter."],
  ["C:sub/%(title)s.%(ext)s", "Folder segments cannot be empty, '..', or a drive letter."],
  ["%(title)s [%(id)s]", "Must contain %(ext)s for the file extension."],
]) {
  const res = previewFilename(badTpl, "standard", "off", "auto");
  assert.equal(res.ok, false, badTpl);
  assert.equal(res.state, "bad", badTpl);
  assert.equal(res.preview, "", badTpl);
  assert.equal(res.noteKey, expectedKey, badTpl);
}

// 10. UTF-8 byte truncation never splits multi-byte characters and trims trailing spaces/dots
assert.equal(cutUtf8Bytes("a—b", 3), "a");
assert.equal(cutUtf8Bytes("abc .  ", 10), "abc");
assert.equal(cutUtf8Bytes("abc .  def", 6), "abc");
assert.equal(cutUtf8Bytes("😀😀", 5), "😀");

// 11. DOM-ish smoke for renderTemplatePreview()
function makeEl() {
  const set = new Set();
  return {
    value: "",
    textContent: "",
    classList: {
      toggle(c, on) { if (on) set.add(c); else set.delete(c); },
      add(c) { set.add(c); },
      remove(c) { set.delete(c); },
      contains(c) { return set.has(c); },
    },
  };
}
const els = {
  tplPreview: makeEl(),
  tplPreviewOut: makeEl(),
  tplPreviewNote: makeEl(),
  setTemplate: makeEl(),
  setNameLength: makeEl(),
  setSubfolders: makeEl(),
  setContainer: makeEl(),
};
const $ = (id) => els[id] || null;
const t = (k, vars) => vars ? k.replace(/\{(\w+)\}/g, (_, n) => vars[n]) : k;
""" + render_src + r"""

els.setTemplate.value = "%(album)s %(title).10s.%(ext)s";
els.setNameLength.value = "standard";
els.setSubfolders.value = "off";
els.setContainer.value = "mkv";
renderTemplatePreview();
assert.equal(els.tplPreview.classList.contains("is-warn"), true);
assert.equal(els.tplPreview.classList.contains("is-bad"), false);
assert.equal(els.tplPreviewOut.classList.contains("hidden"), false);
assert.ok(els.tplPreviewOut.textContent.endsWith(".mkv"));
assert.equal(els.tplPreviewNote.classList.contains("hidden"), false);
assert.ok(els.tplPreviewNote.textContent.includes("%(album)s"));

els.setTemplate.value = "";
renderTemplatePreview();
assert.equal(els.tplPreview.classList.contains("is-bad"), true);
assert.equal(els.tplPreviewOut.classList.contains("hidden"), true);
assert.equal(els.tplPreviewNote.textContent, "Cannot be empty — Save will reject a blank template.");

els.setTemplate.value = TPL_DEFAULT;
renderTemplatePreview();
assert.equal(els.tplPreview.classList.contains("is-bad"), false);
assert.equal(els.tplPreview.classList.contains("is-warn"), false);
assert.equal(els.tplPreviewNote.classList.contains("hidden"), true);
assert.equal(els.tplPreviewNote.textContent, "");
console.log("OK");
"""
    proc = subprocess.run(
        ["node", "-e", script],
        capture_output=True, text=True, check=False,
    )
    assert proc.returncode == 0, f"stdout:\n{proc.stdout}\nstderr:\n{proc.stderr}"
    assert "OK" in proc.stdout


def test_android_instrumentation_expects_the_hashed_direct_link_names():
    """The on-device download tests follow the generic-url-id change too."""
    adir = Path(__file__).resolve().parents[1] / "android/app/src/androidTest/java/com/suravidl/app"
    eng = (adir / "EngineDownloadTest.kt").read_text(encoding="utf-8")
    aud = (adir / "AudioPresetTest.kt").read_text(encoding="utf-8")
    assert "tiny [tiny].mp4" not in eng
    assert "tone [tone].mp3" not in aud
    assert "[0-9a-f]{12}" in eng and "[0-9a-f]{12}" in aud
