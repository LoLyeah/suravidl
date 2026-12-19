"""v0.50.2 popup open/close transition regression tests.

The popup audit (after 3b639f8 fixed the FAQ bay door) reproduced five real
defects in Chromium against the shared overlay lifecycle and tour:

1. Closing any modal mid-open snapped straight to `opacity: 0` and
   `scale(.97) translateY(6px)` with zero CSS transition, because
   `.overlay.closing` set `animation: none` and the end state in the same
   style change (also a classic WebKit snap risk even after settle).
2. `#tourShade` had no open or close transition at all — it blinked in/out
   via `display: none`.
3. Under `prefers-reduced-motion: reduce`, `closeModal()`, `closePlayer()`,
   and `dismiss()` still scheduled a `setTimeout(..., 0)` and left `.closing`
   / `.leaving` on the element for a tick instead of settling synchronously.
4. Nested Escape and focus handoffs misbehaved: a single Escape closed both
   `#playModal` and `#folderModal`, `#confirmModal` (DOM #2, z-index 70)
   rendered under six later overlays, `openExtGuide()` lost the trigger focus
   and let the closing FAQ steal focus 170 ms later, and `#diagModal` /
   `#faqModal` lacked backdrop click handlers.
5. `.overlay.closing` remained interactive (`pointer-events: auto`), so a tap
   on a fading dialog could hit it mid-exit.

These tests pin the repaired CSS/JS contracts and run a dependency-free Node
simulation of the real `openModal`/`closeModal`/`dismiss` helpers.
"""
from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "src" / "suravidl_engine" / "web"
APP = (WEB / "app.js").read_text(encoding="utf-8")
CSS = (WEB / "style.css").read_text(encoding="utf-8")
HTML = (WEB / "index.html").read_text(encoding="utf-8")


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


def _fn(name: str) -> str:
    i = APP.index("function " + name)
    return APP[i:].split("\nfunction ", 1)[0]


def test_overlay_closing_blocks_clicks_and_confirm_stacks_above():
    closing = _block(".overlay.closing {")
    assert "pointer-events: none" in closing
    assert "opacity" not in closing
    assert "animation" not in closing
    assert "var(--e-in)" in _block(".overlay.closing .modal {")
    confirm = _block("#confirmModal {")
    assert "z-index: 80" in confirm


def test_tour_shade_has_open_and_close_transitions_without_ring_transition():
    shade = _block("#tourShade {")
    assert "animation" not in shade
    assert "opacity" not in shade
    assert "#tourShade.closing {" not in CSS
    ring_open = _block("#tourShade .tour-ring {")
    assert "animation: fade var(--t-base) var(--e-out) none" in ring_open
    ring_close = _block("#tourShade.closing .tour-ring {")
    assert "animation: none" in ring_close
    assert "opacity: 0" in ring_close
    assert "transition: opacity var(--t-fast) var(--e-in)" in ring_close
    card_open = _block("#tourShade .tour-card {")
    assert "animation: modalIn var(--t-base) var(--e-out) none" in card_open
    card_close = _block("#tourShade.closing .tour-card {")
    assert "animation: none" in card_close
    assert "opacity: 0" in card_close
    assert "pointer-events: none" in card_close
    assert "transform: scale(.97) translateY(6px)" in card_close
    assert "var(--t-fast) var(--e-in)" in card_close
    # .tour-ring itself must remain transition-free (v0.50 perf rule)
    assert "transition" not in _block(".tour-ring {")


def test_popups_do_not_root_backdrop_during_open_or_close():
    # Neither overlay/shade container may animate/transition opacity (creates a
    # Chromium Backdrop Root that kills backdrop-filter on .modal / .tour-card).
    for sel in (".overlay {", ".overlay.closing {", "#tourShade {"):
        blk = _block(sel)
        assert "opacity" not in blk, sel
        assert "fade" not in blk, sel
    assert "#tourShade.closing {" not in CSS
    # modalIn must be transform-only so unblurred page text never bleeds through.
    modal_in = _block("@keyframes modalIn {")
    assert "transform" in modal_in
    assert "opacity" not in modal_in


def test_every_overlay_has_backdrop_click_and_no_raw_hidden_toggle():
    modal_ids = re.findall(r'<div id="([^"]+)" class="overlay hidden"', HTML)
    assert set(modal_ids) == {
        "diagModal", "confirmModal", "folderModal", "playModal",
        "whatsNewModal", "logModal", "faqModal", "extModal",
    }
    for mid in modal_ids:
        assert f'$("{mid}").classList.add("hidden")' not in APP, mid
        assert f'$("{mid}").classList.remove("hidden")' not in APP, mid
    assert "diagModal.onclick" in APP
    assert "faqModal.onclick" in APP


def test_nested_escape_and_reduced_motion_guards_are_wired():
    assert "function topOverlay(" in APP
    assert "function isTopModal(" in APP
    assert "if (e.key === \"Escape\" && isTopModal(modal) && !modal.classList.contains(\"closing\"))" in APP
    assert "if (e.key === \"Escape\" && isTopModal($(\"playModal\")) && !$(\"playModal\").classList.contains(\"closing\"))" in APP
    # Global Escape routes top playModal through closePlayer() and respects closing state
    esc_block = APP[APP.index('document.addEventListener("keydown", (e) => {\n  if (e.key !== "Escape")'):]
    esc_block = esc_block[:esc_block.index("\n});") + 4]
    assert "topOverlay(openAll)" in esc_block
    assert 'if (top && top.classList.contains("closing")) return;' in esc_block
    assert 'if (top === $("playModal")) { closePlayer(); return; }' in esc_block
    # Reduced-motion immediate paths
    assert "if (motionMs(1) === 0)" in _fn("dismiss")
    assert "if (motionMs(1) === 0)" in _fn("closeModal")
    assert "if (motionMs(1) === 0)" in _fn("tourEnd")
    assert "const clearDelay = motionMs(180);" in _fn("closePlayer")


def test_modal_lifecycle_state_machine_in_node():
    start = APP.index("function dismiss(")
    end = APP.index("/* ---------- clipboard ---------- */")
    src = APP[start:end]
    script = r"""
const assert = require("node:assert/strict");
""" + src + r"""

let nextTimer = 1;
const timers = new Map();
let reduced = false;
let overlays = [];
let keyListeners = [];
let activeEl = null;
const byId = new Map();
let reflows = 0;

global.motionMs = (ms) => (reduced ? 0 : ms);
global.setTimeout = (fn, ms) => {
  const id = nextTimer++;
  timers.set(id, { fn, ms });
  return id;
};
global.clearTimeout = (id) => { timers.delete(id); };
global.getComputedStyle = (el) => ({
  opacity: el._liveOpacity ?? "1",
  transform: el._liveTransform ?? "none",
});
global.$ = (id) => byId.get(id) || null;
global.document = {
  get activeElement() { return activeEl; },
  contains(el) { return !!el && el._connected !== false; },
  querySelectorAll(sel) {
    if (sel === ".overlay:not(.hidden)") return overlays.filter((o) => !o.classList.contains("hidden"));
    if (sel === ".overlay:not(.hidden):not(.closing)") return overlays.filter((o) => !o.classList.contains("hidden") && !o.classList.contains("closing"));
    return [];
  },
  addEventListener(ev, fn) { if (ev === "keydown") keyListeners.push(fn); },
  removeEventListener(ev, fn) { if (ev === "keydown") keyListeners = keyListeners.filter((f) => f !== fn); },
};

function makeClassList(initial = []) {
  const s = new Set(initial);
  return {
    add(...xs) { xs.forEach((x) => s.add(x)); },
    remove(...xs) { xs.forEach((x) => s.delete(x)); },
    contains(x) { return s.has(x); },
    _raw() { return [...s]; },
  };
}

function makeButton(id, owner) {
  return {
    id,
    disabled: false,
    offsetParent: {},
    _connected: true,
    focusedCount: 0,
    focusOpts: null,
    focus(opts) { activeEl = this; this.focusedCount++; this.focusOpts = opts || null; },
    closest(sel) {
      if (sel === ".overlay.closing" && owner && owner.classList.contains("closing")) return owner;
      return null;
    },
  };
}

function makeModal(id) {
  const listeners = new Map();
  const card = {
    style: { opacity: "", transform: "", animation: "" },
    _liveOpacity: "1",
    _liveTransform: "none",
  };
  const m = {
    id,
    style: { opacity: "", animation: "" },
    _liveOpacity: "1",
    _closeTimer: 0,
    _closeEnd: null,
    _trap: null,
    _returnFocus: null,
    classList: makeClassList(["overlay", "hidden"]),
    buttons: [],
    get offsetWidth() { reflows++; return 100; },
    querySelector(sel) { return sel === ".modal" ? card : null; },
    querySelectorAll() { return this.buttons; },
    contains(el) { return this.buttons.includes(el); },
    addEventListener(ev, fn) {
      if (!listeners.has(ev)) listeners.set(ev, []);
      listeners.get(ev).push(fn);
    },
    removeEventListener(ev, fn) {
      if (!listeners.has(ev)) return;
      listeners.set(ev, listeners.get(ev).filter((f) => f !== fn));
    },
    listenerCount(ev) { return (listeners.get(ev) || []).length; },
    dispatch(ev, payload) {
      for (const fn of [...(listeners.get(ev) || [])]) fn(payload);
    },
    card,
  };
  m.buttons.push(makeButton(id + "Btn1", m));
  m.buttons.push(makeButton(id + "Btn2", m));
  byId.set(id, m);
  overlays.push(m);
  return m;
}

function flushTimers() {
  for (const [id, entry] of [...timers.entries()]) {
    timers.delete(id);
    entry.fn();
  }
}

const confirmModal = makeModal("confirmModal");
const faqModal = makeModal("faqModal");
const extModal = makeModal("extModal");
const faqTrigger = makeButton("faqBtn", null);

// 1. Normal open -> close captures starting state, filters transitionend, cleans up
activeEl = faqTrigger;
openModal(faqModal);
assert.equal(faqModal.classList.contains("hidden"), false);
assert.equal(activeEl, faqModal.buttons[0]);
assert.equal(faqModal.buttons[0].focusOpts?.preventScroll, true);
assert.equal(keyListeners.length, 1);

const beforeReflows = reflows;
faqModal._liveOpacity = "0.52";
faqModal.card._liveOpacity = "0.52";
faqModal.card._liveTransform = "matrix(1, 0, 0, 1, 0, 4.79)";
closeModal(faqModal);
assert.ok(reflows > beforeReflows, "must force reflow between pinning start state and adding .closing");
assert.equal(faqModal.classList.contains("closing"), true);
assert.equal(faqModal.style.animation, "", "overlay must not be frozen or animated");
assert.equal(faqModal.style.opacity, "", "overlay opacity must stay untouched");
assert.equal(faqModal.card.style.animation, "none");
assert.equal(faqModal.card.style.opacity, "");
assert.equal(faqModal.card.style.transform, "");
assert.equal(faqModal.listenerCount("transitionend"), 1);
assert.equal(timers.size, 1);

// Double close while closing is a no-op
const origTimer = faqModal._closeTimer;
closeModal(faqModal);
assert.equal(faqModal._closeTimer, origTimer);
assert.equal(faqModal.listenerCount("transitionend"), 1);
assert.equal(timers.size, 1);

// Wrong target / wrong property transitionend ignored
faqModal.dispatch("transitionend", { target: faqModal, propertyName: "opacity" });
faqModal.dispatch("transitionend", { target: faqModal.card, propertyName: "transform" });
assert.equal(faqModal.classList.contains("hidden"), false);

// Matching transitionend completes and cleans up everything
faqModal.dispatch("transitionend", { target: faqModal.card, propertyName: "opacity" });
assert.equal(faqModal.classList.contains("hidden"), true);
assert.equal(faqModal.classList.contains("closing"), false);
assert.equal(faqModal.style.animation, "");
assert.equal(faqModal.card.style.animation, "");
assert.equal(faqModal.listenerCount("transitionend"), 0);
assert.equal(timers.size, 0);
assert.equal(keyListeners.length, 0);
assert.equal(activeEl, faqTrigger);

// 2. Reopen mid-close disarms timer/listener, clears inline style, preserves _returnFocus
openModal(faqModal);
closeModal(faqModal);
assert.equal(timers.size, 1);
activeEl = faqModal.buttons[1];
openModal(faqModal);
assert.equal(faqModal.classList.contains("closing"), false);
assert.equal(faqModal.classList.contains("hidden"), false);
assert.equal(faqModal.style.animation, "");
assert.equal(faqModal.card.style.animation, "");
assert.equal(timers.size, 0);
assert.equal(faqModal.listenerCount("transitionend"), 0);
assert.equal(faqModal._returnFocus, faqTrigger, "reopening mid-close preserves the original trigger");

// Calling openModal when already open does not clobber _returnFocus
const savedReturn = faqModal._returnFocus;
activeEl = faqModal.buttons[0];
openModal(faqModal);
assert.equal(faqModal._returnFocus, savedReturn);

// 3. Fallback timer closes when transitionend never fires
closeModal(faqModal);
assert.equal(timers.size, 1);
flushTimers();
assert.equal(faqModal.classList.contains("hidden"), true);
assert.equal(faqModal.listenerCount("transitionend"), 0);
assert.equal(timers.size, 0);

// 4. Nested handoff: FAQ closes and extModal opens in same tick
activeEl = faqTrigger;
openModal(faqModal);
activeEl = faqModal.buttons[1]; // user clicked "extension, step by step" inside FAQ
closeModal(faqModal);
openModal(extModal);
assert.equal(extModal._returnFocus, faqTrigger, "extModal inherits FAQ's return target");
assert.equal(activeEl, extModal.buttons[0]);
faqModal.dispatch("transitionend", { target: faqModal.card, propertyName: "opacity" });
assert.equal(activeEl, extModal.buttons[0], "closing FAQ must not steal focus from extModal");
closeModal(extModal);
extModal.dispatch("transitionend", { target: extModal.card, propertyName: "opacity" });
assert.equal(activeEl, faqTrigger, "closing extModal returns focus to faqBtn");

// 5. topOverlay puts confirmModal above later DOM overlays
openModal(faqModal);
openModal(confirmModal);
assert.equal(topOverlay(), confirmModal);
assert.equal(isTopModal(confirmModal), true);
assert.equal(isTopModal(faqModal), false);
closeModal(confirmModal);
confirmModal.dispatch("transitionend", { target: confirmModal.card, propertyName: "opacity" });
closeModal(faqModal);
faqModal.dispatch("transitionend", { target: faqModal.card, propertyName: "opacity" });

// 6. Reduced motion: synchronous close & toast dismiss, zero timers, zero listeners
reduced = true;
activeEl = faqTrigger;
openModal(faqModal);
closeModal(faqModal);
assert.equal(faqModal.classList.contains("hidden"), true);
assert.equal(faqModal.classList.contains("closing"), false);
assert.equal(timers.size, 0);
assert.equal(faqModal.listenerCount("transitionend"), 0);
assert.equal(activeEl, faqTrigger);

let toastRemoved = false;
const fakeToast = {
  parentNode: {},
  classList: makeClassList(["toast"]),
  remove() { toastRemoved = true; this.parentNode = null; },
};
dismiss(fakeToast);
assert.equal(toastRemoved, true);
assert.equal(timers.size, 0);
"""
    env = os.environ.copy()
    env.pop("NODE_OPTIONS", None)
    res = subprocess.run(
        ["node", "-e", script],
        capture_output=True,
        text=True,
        env=env,
        timeout=15,
    )
    assert res.returncode == 0, f"node failed:\nSTDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}"


def test_tour_lifecycle_state_machine_in_node():
    start = APP.index("let TOUR_ON = false;")
    end = APP.index("function wireWelcome()")
    src = APP[start:end]
    script = r"""
const assert = require("node:assert/strict");
const TOUR = [{ tab: "download", sel: ".footrow", title: "Step 1", body: "Body 1" }];
""" + src + r"""

let nextTimer = 1;
const timers = new Map();
let reduced = false;
let activeEl = null;
let reflows = 0;
let rafId = 1;
const rafs = new Map();

global.motionMs = (ms) => (reduced ? 0 : ms);
global.t = (s) => s;
global.showTab = () => {};
global.showSettingsTab = () => {};
global.setTimeout = (fn, ms) => {
  const id = nextTimer++;
  timers.set(id, { fn, ms });
  return id;
};
global.clearTimeout = (id) => { timers.delete(id); };
global.requestAnimationFrame = (fn) => {
  const id = rafId++;
  rafs.set(id, fn);
  return id;
};
global.cancelAnimationFrame = (id) => { rafs.delete(id); };
global.getComputedStyle = (el) => ({
  opacity: el._liveOpacity ?? "1",
  transform: el._liveTransform ?? "none",
});

function makeClassList(initial = []) {
  const s = new Set(initial);
  return {
    add(...xs) { xs.forEach((x) => s.add(x)); },
    remove(...xs) { xs.forEach((x) => s.delete(x)); },
    contains(x) { return s.has(x); },
  };
}

function makeEl(id, initialClasses = []) {
  const listeners = new Map();
  return {
    id,
    textContent: "",
    _connected: true,
    _liveOpacity: "1",
    _liveTransform: "none",
    style: { opacity: "", transform: "", animation: "", left: "", top: "", width: "", height: "" },
    classList: makeClassList(initialClasses),
    get offsetWidth() { reflows++; return 100; },
    focus(opts) { activeEl = this; this.focusOpts = opts || null; },
    addEventListener(ev, fn) {
      if (!listeners.has(ev)) listeners.set(ev, []);
      listeners.get(ev).push(fn);
    },
    removeEventListener(ev, fn) {
      if (!listeners.has(ev)) return;
      listeners.set(ev, listeners.get(ev).filter((f) => f !== fn));
    },
    listenerCount(ev) { return (listeners.get(ev) || []).length; },
    dispatch(ev, payload) {
      for (const fn of [...(listeners.get(ev) || [])]) fn(payload);
    },
  };
}

const shade = makeEl("tourShade", ["hidden"]);
const ring = makeEl("tourRing", ["tour-ring"]);
const card = makeEl("tourCard", ["tour-card"]);
const tourTitle = makeEl("tourTitle");
const tourBody = makeEl("tourBody");
const tourCount = makeEl("tourCount");
const tourNextBtn = makeEl("tourNext");
const trigger = makeEl("tourBtn");
const byId = new Map([
  ["tourShade", shade],
  ["tourRing", ring],
  ["tourCard", card],
  ["tourTitle", tourTitle],
  ["tourBody", tourBody],
  ["tourCount", tourCount],
  ["tourNext", tourNextBtn],
]);
global.$ = (id) => byId.get(id) || null;
global.window = {
  innerWidth: 1280,
  innerHeight: 800,
  addEventListener() {},
  removeEventListener() {},
};
global.document = {
  get activeElement() { return activeEl; },
  contains(el) { return !!el && el._connected !== false; },
  querySelector() { return { getBoundingClientRect: () => ({ left: 20, top: 40, width: 100, height: 30, bottom: 70 }) }; },
};

function flushTimers() {
  for (const [id, entry] of [...timers.entries()]) {
    timers.delete(id);
    entry.fn();
  }
}

// 1. Mid-open close freezes ring & card (never shade), ignores wrong targets, finishes on card opacity
activeEl = trigger;
startTour();
assert.equal(shade.classList.contains("hidden"), false);
assert.equal(activeEl, tourNextBtn);

const beforeReflows = reflows;
shade._liveOpacity = "1";
ring._liveOpacity = "0.45";
card._liveOpacity = "1";
card._liveTransform = "matrix(1, 0, 0, 1, 0, 5.2)";
tourEnd();
assert.ok(reflows > beforeReflows, "must force reflow before adding .closing");
assert.equal(shade.classList.contains("closing"), true);
assert.equal(shade.style.animation, "", "shade must not be frozen or animated");
assert.equal(shade.style.opacity, "", "shade opacity must stay untouched");
assert.equal(ring.style.animation, "none");
assert.equal(ring.style.opacity, "", "ring inline opacity cleared so CSS transition runs");
assert.equal(card.style.animation, "none");
assert.equal(card.style.opacity, "");
assert.equal(card.style.transform, "");
assert.equal(shade.listenerCount("transitionend"), 1);
assert.equal(timers.size, 1);

// Wrong target / wrong property transitionend ignored
shade.dispatch("transitionend", { target: shade, propertyName: "opacity" });
shade.dispatch("transitionend", { target: ring, propertyName: "opacity" });
shade.dispatch("transitionend", { target: card, propertyName: "transform" });
assert.equal(shade.classList.contains("hidden"), false);

// Matching card opacity transitionend finishes and cleans up
shade.dispatch("transitionend", { target: card, propertyName: "opacity" });
assert.equal(shade.classList.contains("hidden"), true);
assert.equal(shade.classList.contains("closing"), false);
assert.equal(ring.style.animation, "");
assert.equal(card.style.animation, "");
assert.equal(shade.listenerCount("transitionend"), 0);
assert.equal(timers.size, 0);
assert.equal(activeEl, trigger);

// 2. Reopen mid-close disarms timer/listener and clears ring/card inline state
startTour();
tourEnd();
assert.equal(timers.size, 1);
startTour();
assert.equal(shade.classList.contains("closing"), false);
assert.equal(shade.classList.contains("hidden"), false);
assert.equal(ring.style.animation, "");
assert.equal(card.style.animation, "");
assert.equal(timers.size, 0);
assert.equal(shade.listenerCount("transitionend"), 0);

// 3. Fallback timer closes when transitionend never fires
tourEnd();
assert.equal(timers.size, 1);
flushTimers();
assert.equal(shade.classList.contains("hidden"), true);
assert.equal(shade.listenerCount("transitionend"), 0);
assert.equal(timers.size, 0);

// 4. Reduced motion closes synchronously with zero timers/listeners and restored focus
reduced = true;
activeEl = trigger;
startTour();
tourEnd();
assert.equal(shade.classList.contains("hidden"), true);
assert.equal(shade.classList.contains("closing"), false);
assert.equal(timers.size, 0);
assert.equal(shade.listenerCount("transitionend"), 0);
assert.equal(activeEl, trigger);
"""
    env = os.environ.copy()
    env.pop("NODE_OPTIONS", None)
    res = subprocess.run(
        ["node", "-e", script],
        capture_output=True,
        text=True,
        env=env,
        timeout=15,
    )
    assert res.returncode == 0, f"node failed:\nSTDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}"
