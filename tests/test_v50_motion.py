"""v0.50 motion audit fixes — pin the 12 findings and preserved choreography."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "src/suravidl_engine/web"
CSS = (WEB / "style.css").read_text(encoding="utf-8")
APP = (WEB / "app.js").read_text(encoding="utf-8")
POPUP_CSS = (ROOT / "extension/popup.css").read_text(encoding="utf-8")
OPTS_CSS = (ROOT / "extension/options.css").read_text(encoding="utf-8")
MAIN_KT = (ROOT / "android/app/src/main/java/com/suravidl/app/MainActivity.kt").read_text(encoding="utf-8")


def _block(marker, text=CSS):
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


def _fn(name):
    i = APP.index("function " + name)
    return APP[i:].split("\nfunction ", 1)[0]


def test_finding_1_progress_bar_uses_compositor_scaleX():
    fill = _block(".bar .fill {")
    assert "width: 100%" in fill
    assert "transform-origin: left" in fill
    assert "transform: scaleX(0)" in fill
    active = _block(".bar .fill.active {")
    assert "transition: transform var(--t-poll) linear" in active
    assert "width" not in active
    indet = _block(".bar .fill.indet {")
    assert "scaleX(1)" in indet and "width:" not in indet
    assert "fill.style.width" not in APP
    assert "fill.style.transform" in APP and "scaleX(" in APP


def test_finding_2_row_expand_uses_no_layout_transitions():
    det = _block(".jdetails {")
    grid = _block(".jdetails .jdgrid {")
    assert "grid-template-rows" not in det
    assert "transition" not in det and "margin-top" not in det
    assert "transition" not in grid and "animation" not in grid
    open_grid = _block(".job.open .jdetails .jdgrid {")
    assert "animation: jdIn var(--t-fast) var(--e-out)" in open_grid
    jd = _block("@keyframes jdIn {")
    assert "opacity" in jd and "translateY(-4px)" in jd
    chev = _block(".jobtitle .chev {")
    assert "transition: transform var(--t-fast) var(--e-out)" in chev


def test_finding_3_queue_filter_sort_delete_and_base_job():
    # base .job carries no unconditional animation
    job = _block(".job {")
    assert "animation" not in job
    assert "function markRowEnter(" in APP
    assert "markRowEnter(row)" in APP
    # applyQueueFilter uses byId Map in settle and caps .leaving to 8 rows
    flt = _fn("applyQueueFilter")
    assert "LAST_JOBS || []).find" not in flt
    assert "byId.get(row.dataset.id)" in flt
    assert "leavingCount < 8" in flt
    # refreshJobs empty branch passes explicit keepView = false
    rj = _fn("refreshJobs")
    assert "forEach(leaveRow)" not in rj
    assert "leaveRow(r, false)" in rj
    # leaveRow batches multi-row removals into one pass
    lr = _fn("leaveRow")
    assert "leaveRow._q" in lr and "requestAnimationFrame" in lr


def test_finding_4_theming_scoped_and_inside_no_preference():
    assert "html.theming *" not in CSS
    assert "html.theming *::before" not in CSS
    block = _block("@media (prefers-reduced-motion: no-preference)")
    for sel in ("html.theming body", "html.theming header", "html.theming .tabs",
                "html.theming .card", "html.theming .modal", "html.theming .transport",
                "html.theming .btn", "html.theming .swatch",
                "html.theming .modal-foot", "html.theming .bin"):
        assert sel in block
    # the aside has no paint of its own; the tiles do (audit 2, #6)
    assert "html.theming .bins" not in block
    assert "var(--t-slow)" in block
    th = _fn("applyTheme")
    assert "motionMs(1) > 0" in th


def test_finding_5_extension_reduced_motion_and_breathe():
    red = _block("@media (prefers-reduced-motion: reduce)", POPUP_CSS)
    assert "!important" in red
    assert "animation: none !important" in red
    assert "transition: none !important" in red
    breathe = _block("@keyframes breathe {", POPUP_CSS)
    assert "opacity" in breathe and "filter" not in breathe
    assert ".ghost.busy" in POPUP_CSS
    assert ".send.busy, .linksend.busy, .ghost.busy" in POPUP_CSS


def test_finding_6_bay_and_faq_doors_fold_height_without_max_height_or_clipping():
    # v0.50.2 fix: ec0fd02 stripped the height transition down to opacity-only,
    # making FAQ answers snap open/shut. The shared door now transitions
    # explicit px height + opacity on the house tokens, clears inline height
    # and overflow once settled, and never uses max-height (no clipping).
    for marker in ("#ovBlock .bay-body {", ".faq-body {"):
        blk = _block(marker)
        assert "max-height" not in blk
        assert "overflow: hidden" not in blk
        assert "display: flow-root" in blk
        assert "transition: height var(--t-base) var(--e-out), opacity var(--t-base) var(--e-out)" in blk
    door = _fn("wireBayDoor")
    assert "maxHeight" not in door
    assert "scrollHeight" in door
    assert 'ev.target !== body || ev.propertyName !== "height"' in door
    assert 'body.style.height = ""' in door
    assert 'body.style.overflow = ""' in door
    assert "motionMs(1) === 0" in door
    assert "motionMs(300)" in door


def test_finding_7_tour_ring_is_passive_raf_and_step_only():
    ring = _block(".tour-ring {")
    assert "transition" not in ring
    step = _block(".tour-ring.tour-step {")
    assert "var(--t-fast) var(--e-out)" in step
    st = _fn("startTour")
    assert "{ passive: true }" in st and "{ passive: true, capture: true }" in st
    assert "function tourSchedulePlace(" in APP
    assert "requestAnimationFrame" in _fn("tourSchedulePlace")
    end = _fn("tourEnd")
    assert 'ring.style.left = ""' in end and 'ring.style.width = ""' in end


def test_finding_8_close_player_and_lifecycle_timers():
    cp = _fn("closePlayer")
    assert "PLAY_NODE.pause()" in cp
    assert "_clearTimer" in cp
    op = _fn("openPlayerSrc")
    assert "_clearTimer" in op
    cm = _fn("closeModal")
    assert "transitionend" in cm and "motionMs(170)" in cm
    dm = _fn("dismiss")
    assert "animationend" in dm and "motionMs(260)" in dm
    rj = _fn("updateJobRow")
    assert 'fresh.classList.remove("landed"), 720' not in rj
    assert "animationend" in rj and "motionMs(560)" in rj


def test_finding_9_shimmer_reduced_motion_queued_and_android_pause():
    red = _block("@media (prefers-reduced-motion: reduce)")
    assert ".bar .fill.active::after { display: none; }" in red
    assert ".get.busy" in red and ".ghost-sm.busy" in red
    jr = _fn("jobRow")
    assert 'j.status === "queued"' in jr
    assert "override fun onPause()" in MAIN_KT and "webView.onPause()" in MAIN_KT
    assert "override fun onResume()" in MAIN_KT and "webView.onResume()" in MAIN_KT


def test_finding_10_content_in_excludes_jobs_and_show_sub_marks_arrival():
    assert ".tab-in .card > *" not in CSS
    assert ".tab-in .card > :not(#jobs)" in CSS
    assert ".spanel-in > :not(.card):not(.transport)" in CSS
    assert 'markArrival(incoming, "spanel-in")' in _fn("showSub")


def test_finding_11_armed_bar_waits_to_clear_text():
    ov = _fn("renderOvCount")
    assert "transitionend" in ov and "motionMs(260)" in ov


def test_finding_12_tokens_press_feedback_and_undefined_ink():
    assert "var(--ink)" not in CSS
    assert ".15s" not in CSS
    assert ".18s" not in CSS
    assert ".12s" not in POPUP_CSS
    assert ".24s" not in POPUP_CSS
    for sel in (".btn {", ".get {", ".ghost-sm {", ".chip {", ".swatch {", ".tab {", ".stab {", ".subbtn {"):
        blk = _block(sel)
        assert "transform var(--t-fast) var(--e-out)" in blk, f"{sel} missing transform transition"
    assert "--t-fast:" in POPUP_CSS and "--t-base:" in POPUP_CSS and "--e-out:" in POPUP_CSS
    assert "background-color var(--t-fast) var(--e-out)" in _block(".ghost {", POPUP_CSS)
    assert "border-color var(--t-fast) var(--e-out)" in _block(".ghost {", POPUP_CSS)
    for sel in (".reveal {", ".save {"):
        blk = _block(sel, OPTS_CSS)
        assert "background-color var(--t-fast) var(--e-out)" in blk
        assert "border-color var(--t-fast) var(--e-out)" in blk


def test_do_not_touch_choreography_is_preserved():
    assert "@keyframes stampLand" in CSS and ".38s" in CSS
    assert "@keyframes scanPass" in CSS and ".5s" in CSS
    assert "@keyframes scopeFill" in CSS and ".5s" in _block('.scopes[data-state="live"] .reading {')
    assert "@keyframes ledPulse" in CSS
    assert ".overlay.closing" in CSS and ".overlay.closing .modal" in CSS
    assert ".tab .tab-lbl::after" in CSS and ".badge.badge-in" in CSS
    assert "transform: scale(.97)" in CSS and "transform: scale(.97)" in POPUP_CSS


# --- second audit (2026-12-09): the fix pass's own regressions -------------

def test_no_entrance_storm_on_first_paint():
    """300 rows must not each get an entrance class and a timer on boot."""
    seg = _fn("refreshJobs")
    assert seg.count("markRowEnter(") == 1, "only the incremental branch enters"
    assert "entered < 8" in seg, "a poll adds a few, never a hundred"


def test_a_delete_owns_its_row_and_takes_it_from_the_filter():
    seg = _fn("leaveRow")
    assert "node._deleting = true" in seg
    assert "clearTimeout(node._hideT)" in seg, "a filter fold must not win"
    assert 'classList.remove("swap")' in seg
    assert "onScreen" in seg and "(leaveRow._anim || 0) < 8" in seg, \
        "animate what is visible, and at most eight"
    assert "inBatch" in seg, "the scroll anchor must not be a row in the batch"


def test_the_filter_skips_rows_a_delete_owns():
    seg = _fn("applyQueueFilter")
    assert "if (row._deleting) continue;" in seg
    assert "spot.top < window.innerHeight" in seg, "only visible rows animate out"


def test_the_exit_animation_wins_over_the_swap():
    swap = CSS.index(".swap { animation: swapIn")
    leave = CSS.index(".leaving { animation: leave")
    assert swap < leave, "equal specificity: .leaving must be declared last"
    seg = _fn("markRowSwap")
    assert "setTimeout(clear" in seg and 'remove("swap")' in seg


def test_the_armed_label_survives_a_second_event_of_the_same_turn():
    seg = _fn("renderOvCount")
    assert "bar._clearT && !bar.classList.contains" in seg


def test_the_landed_busy_pulse_is_visible():
    assert ".send.busy:disabled" in POPUP_CSS and "opacity: 1" in POPUP_CSS


def test_the_scope_strip_keeps_its_frost_on_sub_tab_arrival():
    block = CSS[CSS.index(".tab-in > "):CSS.index(".spanel-in .card")]
    assert ":not(.scopes)" in block


def test_the_queue_arrives_with_a_slide_not_a_cut():
    """A tab switch used to cut to the queue: the fix is motion, not opacity."""
    block = CSS[CSS.index(".tab-in #jobs"):]
    rule = block[:block.index("}")]
    assert "animation: jobsIn 120ms var(--e-out)" in rule
    assert "opacity" not in rule, "an ancestor of glass cards must not fade"
    key = CSS[CSS.index("@keyframes jobsIn"):]
    key = key[:key.index("}")]
    assert "transform: translateY(6px)" in key


def test_a_tab_press_has_its_own_feedback():
    assert ".tab:active { background: var(--glass-bg-strong); }" in CSS
