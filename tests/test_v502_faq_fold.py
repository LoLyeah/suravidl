"""v0.50.2 FAQ & bay door fold regression tests.

ec0fd02 ("the queue stops animating layout") changed `#ovBlock .bay-body` and
`.faq-body` from max-height + opacity to opacity-only while leaving dead
`body.style.maxHeight` cleanup and stale comments in `wireBayDoor`. That made
`<details>` jump straight to full height on open and snap back on close while
only the text faded.

These tests pin the repaired contract:
- Both doors transition explicit px `height` + `opacity` using house tokens
  (`--t-base`, `--e-out`), with `display: flow-root` so inner margins stay
  inside the box during and after settling, and no permanent `overflow: hidden`
  or `max-height` that could clip open content.
- `wireBayDoor` measures `scrollHeight`, sets `overflow: hidden` only while
  moving, clears all inline styles on completion/fallback/reduced motion,
  filters `transitionend` to `ev.target === body && ev.propertyName === "height"`,
  and carries no dead `maxHeight` references or stale comments.
- A dependency-free Node simulation exercises the real `wireBayDoor` function
  across open, close, mid-close reversal, rapid triple-click, bubbled child
  events, never-jam fallback, reduced motion, and programmatic open/close.
"""
from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "src" / "suravidl_engine" / "web"
APP = (WEB / "app.js").read_text(encoding="utf-8")
CSS = (WEB / "style.css").read_text(encoding="utf-8")


def _block(marker: str, text: str = CSS) -> str:
    i = text.index(marker)
    start = text.index("{", i)
    depth, j = 0, start
    while j < len(text):
        if text[j] == "{":
            depth += 1
        elif text[j] == "}":
            depth -= 1
            if depth == 0:
                return text[start:j + 1]
        j += 1
    raise AssertionError(f"unbalanced braces after {marker}")


def _door_with_comment() -> str:
    idx = APP.index("function wireBayDoor(")
    comment_start = APP.rindex("/*", 0, idx)
    end = APP.index("\nwireBayDoor(", idx)
    return APP[comment_start:end]


def test_doors_transition_height_and_opacity_on_house_tokens():
    for body_sel, open_sel in (
        ("#ovBlock .bay-body {", "#ovBlock[open] .bay-body {"),
        (".faq-body {", ".faq-item[open] .faq-body {"),
    ):
        body = _block(body_sel)
        opened = _block(open_sel)
        assert "transition: height var(--t-base) var(--e-out), opacity var(--t-base) var(--e-out)" in body
        assert "display: flow-root" in body
        assert "opacity: 0" in body
        assert "opacity: 1" in opened
        assert "max-height" not in body and "max-height" not in opened
        assert "overflow: hidden" not in body and "overflow: hidden" not in opened
        assert "scaleY" not in body and "scaleY" not in opened
        assert "@keyframes" not in body
        assert ".28s" not in body and " ease" not in body


def test_wire_bay_door_has_no_dead_maxheight_or_comment_drift():
    src = _door_with_comment()
    assert "maxHeight" not in src
    assert "max-height" not in src
    # Comment describes the real mechanism
    comment = src.split("function wireBayDoor(", 1)[0]
    assert "scrollHeight" in comment
    assert "overflow" in comment
    assert "opacity" in comment
    # Implementation clears inline height/opacity/overflow and guards transitionend
    fn = src.split("function wireBayDoor(", 1)[1]
    assert 'body.style.height = ""' in fn
    assert 'body.style.opacity = ""' in fn
    assert 'body.style.overflow = ""' in fn
    assert 'body.style.overflow = "hidden"' in fn
    assert 'ev.target !== body || ev.propertyName !== "height"' in fn
    assert "motionMs(1) === 0" in fn
    assert "motionMs(300)" in fn
    # Also check CSS comments around both door blocks
    for marker in ("#ovBlock .bay-body {", ".faq-body {"):
        i = CSS.index(marker)
        comment_ctx = CSS[max(0, i - 450):i]
        assert "max-height" not in comment_ctx


def test_wire_bay_door_state_machine_in_node():
    fn_src = APP[APP.index("function wireBayDoor("):APP.index("\nwireBayDoor($(")]
    script = r"""
const assert = require("node:assert/strict");
""" + fn_src + r"""

function makeHarness({ id = "faq1", scrollHeight = 152, reduced = false } = {}) {
  let nextTimer = 1;
  const timers = new Map();
  let liveHeight = 0;
  let liveOpacity = "0";
  const attrs = new Map();
  let studioExpanded = null;

  global.motionMs = (ms) => (reduced ? 0 : ms);
  global.getComputedStyle = (node) => ({
    opacity: node === body ? liveOpacity : "1",
  });
  global.setTimeout = (fn, ms) => {
    const tid = nextTimer++;
    timers.set(tid, { fn, ms });
    return tid;
  };
  global.clearTimeout = (tid) => { timers.delete(tid); };
  global.$ = (name) => {
    if (name === "studioBtn") {
      return {
        setAttribute(k, v) { if (k === "aria-expanded") studioExpanded = v; },
      };
    }
    return null;
  };

  function makeEmitter() {
    const map = new Map();
    return {
      _map: map,
      addEventListener(type, fn) {
        if (!map.has(type)) map.set(type, new Set());
        map.get(type).add(fn);
      },
      removeEventListener(type, fn) {
        const s = map.get(type);
        if (s) s.delete(fn);
      },
      emit(type, ev) {
        const s = map.get(type);
        if (!s) return;
        for (const fn of [...s]) fn(ev);
      },
      listenerCount(type) {
        return map.get(type) ? map.get(type).size : 0;
      },
    };
  }

  const bodyEmitter = makeEmitter();
  const body = {
    style: { height: "", opacity: "", overflow: "" },
    scrollHeight,
    _doorEnd: null,
    get offsetHeight() { return liveHeight; },
    getBoundingClientRect() { return { height: liveHeight }; },
    addEventListener: bodyEmitter.addEventListener,
    removeEventListener: bodyEmitter.removeEventListener,
    emit: bodyEmitter.emit,
    listenerCount: bodyEmitter.listenerCount,
  };

  const summaryEmitter = makeEmitter();
  const summary = {
    addEventListener: summaryEmitter.addEventListener,
    emit: summaryEmitter.emit,
  };

  const dEmitter = makeEmitter();
  let _open = false;
  const d = {
    id,
    get open() { return _open; },
    set open(v) {
      const next = !!v;
      const changed = next !== _open;
      _open = next;
      if (changed) dEmitter.emit("toggle", {});
    },
    querySelector(sel) {
      if (sel === "summary") return summary;
      if (sel === ".bay-body") return body;
      return null;
    },
    addEventListener: dEmitter.addEventListener,
    setAttribute(k, v) { attrs.set(k, v); },
  };

  function click() {
    let prevented = false;
    summary.emit("click", { preventDefault() { prevented = true; } });
    assert.equal(prevented, true, "summary click must call preventDefault");
  }

  function fireTimers() {
    for (const [tid, entry] of [...timers.entries()]) {
      timers.delete(tid);
      entry.fn();
    }
  }

  wireBayDoor(d, body);
  return {
    d, body, timers, click, fireTimers,
    setLive(h, o) { liveHeight = h; liveOpacity = String(o); },
    getStudioExpanded() { return studioExpanded; },
  };
}

// 1. Open -> settle via height transitionend (ignore opacity & child events)
{
  const h = makeHarness({ scrollHeight: 152 });
  h.click();
  assert.equal(h.d.open, true);
  assert.equal(h.body.style.height, "152px");
  assert.equal(h.body.style.opacity, "1");
  assert.equal(h.body.style.overflow, "hidden");
  assert.equal(h.body.listenerCount("transitionend"), 1);
  assert.equal(h.timers.size, 1);
  assert.equal([...h.timers.values()][0].ms, 300);

  // Bubbled child event and opacity event must NOT settle the door early
  h.body.emit("transitionend", { target: {}, propertyName: "height" });
  h.body.emit("transitionend", { target: h.body, propertyName: "opacity" });
  assert.equal(h.body.style.height, "152px");
  assert.equal(h.body.listenerCount("transitionend"), 1);

  h.body.emit("transitionend", { target: h.body, propertyName: "height" });
  assert.equal(h.d.open, true);
  assert.equal(h.body.style.height, "");
  assert.equal(h.body.style.opacity, "");
  assert.equal(h.body.style.overflow, "");
  assert.equal(h.body.listenerCount("transitionend"), 0);
  assert.equal(h.timers.size, 0);
}

// 2. Close stays open while folding, flips d.open=false only on completion
{
  const h = makeHarness({ scrollHeight: 152 });
  h.d.open = true;
  h.setLive(152, "1");
  h.click();
  assert.equal(h.d.open, true, "must stay open during close fold");
  assert.equal(h.body.style.height, "0px");
  assert.equal(h.body.style.opacity, "0");
  assert.equal(h.body.style.overflow, "hidden");
  assert.equal(h.body.listenerCount("transitionend"), 1);
  assert.equal(h.timers.size, 1);

  h.body.emit("transitionend", { target: h.body, propertyName: "opacity" });
  assert.equal(h.d.open, true, "opacity transitionend must not seal early");

  h.body.emit("transitionend", { target: h.body, propertyName: "height" });
  assert.equal(h.d.open, false);
  assert.equal(h.body.style.height, "");
  assert.equal(h.body.style.opacity, "");
  assert.equal(h.body.style.overflow, "");
  assert.equal(h.body.listenerCount("transitionend"), 0);
  assert.equal(h.timers.size, 0);
}

// 3. Rapid triple-click: shut -> open -> mid-open close -> mid-close reopen
{
  const h = makeHarness({ scrollHeight: 180 });
  h.click(); // open
  assert.equal(h.d.open, true);
  assert.equal(h.body.style.height, "180px");
  assert.equal(h.body.listenerCount("transitionend"), 1);
  assert.equal(h.timers.size, 1);

  h.setLive(84, "0.47");
  h.click(); // mid-open -> close
  assert.equal(h.d.open, true);
  assert.equal(h.body.style.height, "0px");
  assert.equal(h.body.style.opacity, "0");
  assert.equal(h.body.listenerCount("transitionend"), 1, "single live listener");
  assert.equal(h.timers.size, 1, "single live fallback timer");

  h.setLive(42, "0.24");
  h.click(); // mid-close -> reverse back open
  assert.equal(h.d.open, true);
  assert.equal(h.body.style.height, "180px");
  assert.equal(h.body.style.opacity, "1");
  assert.equal(h.body.listenerCount("transitionend"), 1);
  assert.equal(h.timers.size, 1);

  h.body.emit("transitionend", { target: h.body, propertyName: "height" });
  assert.equal(h.d.open, true);
  assert.equal(h.body.style.height, "");
  assert.equal(h.body.style.opacity, "");
  assert.equal(h.body.style.overflow, "");
  assert.equal(h.body.listenerCount("transitionend"), 0);
  assert.equal(h.timers.size, 0);
}

// 4. Mid-close at 0px rectH must not jump to scrollHeight when reversing
{
  const h = makeHarness({ scrollHeight: 120 });
  h.click();
  h.setLive(0, "0");
  h.click(); // close while rectH is still 0
  assert.equal(h.d.open, true);
  assert.equal(h.body.style.height, "0px");
  h.click(); // reverse while rectH is still 0
  assert.equal(h.body.style.height, "120px");
  h.fireTimers();
  assert.equal(h.d.open, true);
  assert.equal(h.body.style.height, "");
  assert.equal(h.body.style.overflow, "");
}

// 5. Fallback timer prevents jamming on open and close
{
  const h = makeHarness({ scrollHeight: 140 });
  h.click();
  h.fireTimers(); // transitionend never arrived
  assert.equal(h.d.open, true);
  assert.equal(h.body.style.height, "");
  assert.equal(h.body.style.opacity, "");
  assert.equal(h.body.style.overflow, "");
  assert.equal(h.body.listenerCount("transitionend"), 0);

  h.setLive(140, "1");
  h.click();
  h.fireTimers(); // transitionend never arrived
  assert.equal(h.d.open, false);
  assert.equal(h.body.style.height, "");
  assert.equal(h.body.style.opacity, "");
  assert.equal(h.body.style.overflow, "");
  assert.equal(h.body.listenerCount("transitionend"), 0);
}

// 6. Reduced motion toggles immediately with zero inline styles/timers/listeners
{
  const h = makeHarness({ scrollHeight: 152, reduced: true });
  h.click();
  assert.equal(h.d.open, true);
  assert.equal(h.body.style.height, "");
  assert.equal(h.body.style.opacity, "");
  assert.equal(h.body.style.overflow, "");
  assert.equal(h.body.listenerCount("transitionend"), 0);
  assert.equal(h.timers.size, 0);

  h.click();
  assert.equal(h.d.open, false);
  assert.equal(h.body.style.height, "");
  assert.equal(h.body.style.opacity, "");
  assert.equal(h.body.style.overflow, "");
  assert.equal(h.body.listenerCount("transitionend"), 0);
  assert.equal(h.timers.size, 0);
}

// 7. Programmatic open/close on #ovBlock syncs studioBtn aria-expanded and clears in-flight state
{
  const h = makeHarness({ id: "ovBlock", scrollHeight: 320 });
  h.d.open = true;
  assert.equal(h.getStudioExpanded(), "true");
  assert.equal(h.body.style.height, "");
  assert.equal(h.timers.size, 0);

  h.setLive(320, "1");
  h.click(); // start closing
  assert.equal(h.timers.size, 1);
  h.d.open = false; // external close mid-flight
  assert.equal(h.getStudioExpanded(), "false");
  assert.equal(h.body.style.height, "");
  assert.equal(h.body.style.opacity, "");
  assert.equal(h.body.style.overflow, "");
  assert.equal(h.body.listenerCount("transitionend"), 0);
  assert.equal(h.timers.size, 0);
}

console.log(JSON.stringify({ ok: true }));
"""
    proc = subprocess.run(
        ["node", "-e", script],
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
        env={k: v for k, v in os.environ.items() if k != "NODE_OPTIONS"},
    )
    assert proc.returncode == 0, f"node simulation failed:\n{proc.stderr}\n{proc.stdout}"
    assert json.loads(proc.stdout.strip()) == {"ok": True}
