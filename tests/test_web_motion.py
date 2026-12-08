"""The UI/UX + motion pass, pinned.

The rule under test, for every one of these: motion exists to make the app's
state legible, so it has to survive a reduced-motion setting, cover the states
that used to be silent (queued, merging, deleting, unsaved), and never fight
the layout. Each assertion names the failure it prevents.
"""
import re
from pathlib import Path

ROOT = Path(__file__).parent.parent
WEB = ROOT / "src/suravidl_engine/web"
APP = (WEB / "app.js").read_text()
HTML = (WEB / "index.html").read_text()
CSS = (WEB / "style.css").read_text()

def _grab(pattern, text=CSS):
    m = re.search(pattern, text)
    assert m, f"pattern not found: {pattern}"
    return m.group(1)


# v0.47.31: the loop is a self-scheduling timer now — 1.2s while work is in
# flight, 10s when the queue is still. The glide follows the ACTIVE cadence
# (that is the one a moving bar is seen against); the idle one is separate.
POLL_MS = int(_grab(r"JOBS_ACTIVE_MS = (\d+)", APP))


def _block(marker, text=CSS):
    """The text from `marker` through its matching closing brace — counted, so
    a brace inside the block cannot truncate it the way `split("}")` does."""
    i = text.index(marker)
    start = text.index("{", i)
    depth, j = 0, start
    while j < len(text):
        if text[j] == "{":
            depth += 1
        elif text[j] == "}":
            depth -= 1
            if depth == 0:
                break
        j += 1
    return text[start:j]


def test_reduced_motion_actually_stops_infinite_animations():
    """The old block set `animation-duration: .001s !important` — which does not
    stop an infinite animation, it runs it a thousand times a second. Measured
    live: the empty-state box was spinning `floaty` at ~1kHz."""
    block = _block("@media (prefers-reduced-motion: reduce)")
    # one iteration is the part that actually stops a loop; a tiny duration
    # alone just makes it faster
    assert "animation-iteration-count: 1 !important" in block
    assert "infinite" not in block


def test_reduced_motion_covers_pseudo_elements():
    """`*` does not match `::before`/`::after`, so the shimmer on the progress
    bar's `::after` kept running at full speed with reduced motion on."""
    block = _block("@media (prefers-reduced-motion: reduce)")
    assert "*::before" in block and "*::after" in block


def test_the_progress_glide_is_paired_with_the_poll_interval():
    """A 220ms width transition against a 1200ms poll animates, then sits dead
    for a second — a stalled-looking download. The glide has to span the whole
    window, which only stays true if the two numbers move together."""
    assert ".bar .fill.active {" in CSS
    seg = _block(".bar .fill.active {")
    assert "var(--t-poll)" in seg and "linear" in seg
    token = float(_grab(r"--t-poll:\s*([\d.]+)s"))
    assert 0.8 * POLL_MS / 1000 <= token <= POLL_MS / 1000, token


def test_queued_and_merging_get_an_indeterminate_bar():
    """They showed nothing at all — and merging is a 15-45s ffmpeg mux, long
    enough to read as a hung engine. A live recording joins them (v0.46.1):
    there is no total, and a fake percentage would be a lie that moves."""
    assert 'const sized = j.status === "downloading" && !j.live;' in APP
    assert '"fill" + (j.status === "queued" ? "" : " active") + (sized ? "" : " indet")' in APP
    assert ".bar .fill.indet" in CSS
    # and the poll must not overwrite the indeterminate width with a "0%"
    assert 'fill && !fill.classList.contains("indet")' in APP


def test_a_queued_job_does_not_print_zero_percent():
    """`0%` next to a moving bar reads as a stall."""
    seg = APP.split("function metaParts(j)")[1].split("\n}")[0]
    assert '...(downloading ? [pct + "%"] : [])' in seg


def test_rows_leave_instead_of_blinking_out():
    """Every disappearance was `innerHTML = ""`; there was no exit anywhere."""
    assert "function leaveRow(" in APP
    assert 'classList.add("leaving")' in APP
    assert "@keyframes leave" in CSS
    # v0.45.13 grew leaveRow (the keepView viewport anchor before the
    # remove) — the window widens with it; the pin itself stays
    seg = APP.split("function leaveRow(")[1][:2000]
    assert "animationend" in APP and "remove()" in seg


def test_the_exit_animates_transform_and_opacity_only():
    """A max-height/padding collapse would relayout the whole queue every frame
    — the constraint the queue's entrance animation already obeys."""
    seg = _block("@keyframes leave")
    assert ".leaving { animation: leave" in CSS      # and something uses it
    assert "transform" in seg and "opacity" in seg
    for layout_prop in ("height", "max-height", "padding"):
        assert layout_prop not in seg


def test_the_row_swap_does_not_move_the_row():
    """`.swap` fired on every poll that changed anything (queued -> downloading
    -> merging -> done) and dropped the whole row 6px each time."""
    seg = _block("@keyframes swapIn")
    assert "translate" not in seg
    assert "opacity" in seg


def test_the_dialog_exit_lands_on_zero_opacity():
    """It transitioned to `opacity: .5` while closeModal() hid the overlay at
    170ms — every dialog was cut off half-visible."""
    seg = _block(".overlay.closing .modal {")
    assert "opacity: 0" in seg


def test_the_player_closes_like_every_other_dialog():
    seg = APP.split("function closePlayer()")[1].split("\n}")[0]
    assert "closeModal(" in seg


def test_android_freezes_the_aurora():
    """Three radial gradients under a 70px blur, re-rastered every frame, on a
    phone — battery spent on decoration while a download is the job."""
    seg = _block('html[data-host="android"] body::before')
    assert "animation: none !important" in seg


def test_a_start_disables_its_button():
    """A start can take most of a second; a button that does not move invites a
    second tap, and the first click had already queued the job."""
    seg = APP.split("async function startJob(url, fmt, preset, playlist, triggerBtn)")[1]
    assert "triggerBtn.disabled = true" in seg.split("try {")[0]
    assert "triggerBtn.disabled = false" in seg
    # every real trigger passes itself in
    assert APP.count(", btn)") >= 2
    for call in ('$("bestBtn")', '$("playlistBtn")', '$("audioMore")'):
        assert call + ")" in APP


def test_a_start_with_no_link_says_so():
    seg = APP.split("async function startJob(")[1].split("try {")[0]
    assert "paste a video link first" in seg


def test_deleting_says_deleting():
    """The settle loop runs up to ~3s after the confirm dialog has gone; the row
    looked untouched the whole time."""
    assert '.job.pending {' in CSS
    seg = APP.split("function deleteButton(j)")[1].split("await settleThenDelete(j)")[0]
    assert 'classList.add("pending")' in seg
    assert '"deleting…"' in seg and '"stopping…"' in seg
    # and a failed delete must not leave the row stuck in that state
    assert 'row.classList.remove("pending")' in APP


def test_settings_edits_are_visible_from_anywhere():
    assert "function markSettingsDirty(on)" in APP
    assert 'classList.toggle("has-dirty", on)' in APP
    assert ".tab.has-dirty .tab-lbl::after" in CSS
    assert "markSettingsDirty(true)" in APP and "markSettingsDirty(false)" in APP


def test_the_option_catalogue_is_reachable_from_a_keyboard():
    """300+ click-only `div`s: the whole yt-dlp option browser was unreachable."""
    assert "function makeOptionRowReachable(" in APP
    assert "makeOptionRowReachable(row, add)" in APP
    assert "function initOptionListKeyboard(" in APP
    assert "initOptionListKeyboard();" in APP
    # roving tabindex: exactly one stop, arrows move inside
    assert 'row.tabIndex = -1' in APP
    assert 'ArrowDown' in APP and 'ArrowUp' in APP
    assert ".optrow:focus-visible" in CSS


def test_focus_keeps_the_field_above_the_sticky_bars():
    """On a phone the keyboard shrinks the viewport and the field being typed
    into ended up under the pinned footer."""
    seg = APP.split('document.addEventListener("focusin"')[1].split("});")[0]
    assert "scrollIntoView" in seg
    assert "getBoundingClientRect" in seg          # only when actually obscured
    assert "prefers-reduced-motion" in seg         # smooth scroll is motion too


def test_a_tab_change_fades_through_instead_of_switching_abruptly():
    """Switching tabs was an instant `display: none` swap: no signal that the
    screen had changed. The fade stays — but v0.37.1 dropped the serial exit
    (.14s out, then in) and the extra .4s panel wash: on a phone the next
    screen only STARTED arriving once the old one had finished leaving.
    v0.37.3 made the arrival opacity-only: a transform on the panel makes it
    a containing block for its `position: fixed` transport (stuck-bar)."""
    assert ".tab-in > :not(.card)" in CSS and "animation: contentIn" in CSS
    assert ".tab-out" not in CSS and "@keyframes tabOut" not in CSS, \
        "the swap waits on an exit again"
    into = _block("@keyframes contentIn")
    assert "opacity" in into
    assert "transform" not in into, \
        "a transform arrival re-anchors the panel's fixed transport (v0.37.3)"
    assert "height" not in into and "max-height" not in into


def test_the_tab_swap_cannot_strand_a_blank_screen():
    """The old swap hung off `animationend` (with a timer backstop) because the
    exit had to finish before the entry began. v0.37.1: the swap is
    synchronous — there is no event left to swallow, so a blank app is not a
    state it can reach. The guards that must survive are the double-fade ones:
    never on first paint, never on a refresh of the visible tab."""
    seg = APP.split("function showTab(")[1].split("TABS.forEach((t) => {")[0]
    assert "animationend" not in seg, "an event can strand the swap again"
    assert '"tab-in"' in seg
    assert "current !== target" in seg, "never fade on first paint"
    assert "includes(incoming)" in seg, \
        "a refresh of the visible tab must not restart the fade"


def test_reduced_motion_reaches_the_tab_fade_without_a_second_path():
    """The fade must not grow its own reduced-motion branch in JS: the global
    rule already shortens every animation to .001s / one iteration, and a
    duplicate check would drift out of step with it."""
    assert "prefers-reduced-motion" not in APP.split("function showTab(")[1][:2000]
    block = _block("@media (prefers-reduced-motion: reduce)")
    assert "animation-duration: .001s !important" in block
    assert "animation-iteration-count: 1 !important" in block
