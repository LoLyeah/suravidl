"""What each release changed — the notes behind the one-time card after an
update.

The web UI shows the entries newer than the version THAT device last ran
(localStorage), once, and waits for "Got it". A fresh install shows nothing.
Settings can re-open the current version's notes any time.

House rule: ENTRIES[0] is the CURRENT version — the suite fails on a version
bump without notes, because the card is only as honest as this list. Text is
user-facing: what THEY get, not how it was built.
"""
from __future__ import annotations

from . import __version__

ENTRIES = [
    {
        "version": "0.51.1",
        "title": "The varnish",
        "items": [
            "The browser extension reaches 0.5.36: a calmer popup with visible status lines, honest stream selection, bigger card buttons, readable quality details and failure reasons on recent downloads.",
            "Extension Options gain a Language choice: Follow the app, English or Bahasa Indonesia. Auto reads the app's own language, so both speak the same language without touching your browser locale.",
            "Clicking the engine pill, a recent row or a quality handoff now raises the running desktop app window first, opening a browser tab only when the app is headless or not focused.",
            "Also fixed: a neutral page-door hint, an amber primary button on JavaScript players, an honest deduplicated tab badge, calm copy on browser-internal pages, and Firefox options opening in their own tab.",
        ],
    },
    {
        "version": "0.51.0",
        "title": "The sheen",
        "items": [
            "Direct links from the phone's sniffer or share sheet now carry a real 12-character id tag instead of repeating the filename; two different clips with the same name no longer collide, and readable names keep their title.",
            "Settings → Media shows a live filename preview under the template field: it follows File name length, Subfolders and container, and warns about unknown tokens or invalid templates before you Save.",
            "The queue is calmer: clean file names, a Stopped filter, saved progress on paused rows, one row of recovery actions, Open Authentication links, Pause all / Resume all, and live total speed.",
            "Settings splits instant look and language from saved downloads, quiets Save until something changes (with Discard), merges duplicate skipping into one choice, adds Reset to defaults and search across sections.",
            "Batch gets its own Preset picker and stops inheriting Link-only clip or title choices; probe shows a thumbnail, uploader and only real qualities; the URL field gains Paste, Clear and drag-and-drop.",
            "Keyboard shortcuts: / focuses the link or search box, Alt+1–4 switch tabs, Ctrl/Cmd+S saves, ? opens the shortcut list; the link box remembers your last five probed links for the session.",
            "Popups keep their full frost from the first frame, update checks run on every launch, and the extension now marks failed jobs as Failed and opens the app from its ready pill.",
            "Android gets a themed splash, Back closes dialogs first, a light-theme sniffer that follows app language, and notification Pause/Quit; desktop tray Quit now warns when downloads are running.",
        ],
    },
    {
        "version": "0.50.4",
        "title": "The frost",
        "items": [
            "Opening any dialog — FAQ, quit confirmation, player, folder, log — now shows the frosted glass at full strength from the first frame, with no split-second flash of the page behind through the panel.",
            "Closing a dialog fades the card only, so the glass keeps its blur all the way out, and the first-run tour's shade follows the same rule.",
            "The startup update check asks every launch again: a release published since your last check is offered at once, not hidden by a cached \"up to date\" answer for six hours; Skip and Later still hold.",
        ],
    },
    {
        "version": "0.50.3",
        "title": "The second coat",
        "items": [
            "Dialogs and the tutorial now open and close smoothly: closing one mid-open used to snap, and the tour just blinked in and out.",
            "The FAQ and the first-run tour catch up with the new settings — the ffmpeg check, the Network manual and the startup pass — and answer panels fold open and closed again instead of snapping.",
            "The ffmpeg row can check for a newer build and update in place, and Settings → Network has a short manual for parallel fragments, retries, speed limit and proxy.",
            "Windows upgrades no longer leave stale files behind: the yt-dlp tab read 2026.10.26 (bundled) while the app already ran 2026.12.12, so \"Update\" answered \"already latest\".",
            "Small fixes: the English page can no longer drift from its translation keys, the dialog stack closes only the top card on Escape, and \"Remove downloaded copy\" stays hidden when there is no downloaded copy.",
        ],
    },
    {
        "version": "0.50.2",
        "title": "The head start",
        "items": [
            "The window now appears straight away while the engine starts behind it, instead of waiting for the engine before the app shows up.",
            "On a Mac, the app no longer unpacks itself into a temporary folder on every launch, so it starts faster. The Mac app is also smaller, and the Windows install drops files it never used.",
            "The engine loads its download tools only when a download actually needs them, which keeps the first screen light.",
            "Update checks wait a few seconds after the window opens, and a fresh \"up to date\" answer is remembered instead of asking GitHub on every start.",
            "If the engine ever fails to start, the window now says why instead of sitting blank.",
        ],
    },
    {
        "version": "0.50.1",
        "title": "The hush",
        "items": [
            "The queue no longer does layout work while it downloads: the progress bar and a row's details animate on the graphics chip, so a phone with several downloads stays responsive.",
            "Filtering or sorting a long queue is instant and no longer makes rows blink. Only what you can see animates, at most eight rows at a time.",
            "Switching theme with hundreds of jobs on screen no longer sweeps a fade across every row — and with reduced motion on, nothing moves at all.",
            "Reduced motion now also stops the busy pulse and the progress shimmer, which used to freeze into a thin stripe across the bar.",
            "The player: closing and reopening no longer leaves a blank frame, and the old audio stops the moment you close it.",
            "The extension's buttons show they are working on every button, not just some of them.",
        ],
    },
    {
        "version": "0.50.0",
        "title": "The encore",
        "items": [
            "A download whose link expires — or one you paused overnight — now finishes. The app goes back to the page it came from, fetches the take again, and continues the file from where it stopped instead of starting at zero.",
            "It only continues when the file on the page is provably the same one. If the page now serves a different version, the app fetches it whole and says so, rather than stitching two files into one broken one.",
            "The page a sniffed link came from now rides with the job, through restarts and pauses, so a retry still knows where to go. Sharing from the phone's in-app browser carries that page too.",
            "The extension's button now appears on any page that is actually playing something, even when no site-specific extractor claims it — the app fetches the page itself.",
            "Finished downloads no longer keep the page address they came from.",
        ],
    },
    {
        "version": "0.49.16",
        "title": "The room",
        "items": [
            "A full disk no longer becomes a wall of failed downloads: the job that cannot fit pauses and says how much room it needs, and everything behind it waits its turn.",
            "When space comes back the queue continues by itself within half a minute — and a job you paused on purpose is never started behind your back.",
            "The queue says it plainly: a banner with the free space, the folder and the amount needed, in both languages.",
            "The filename template has a ? beside it now: the fields worth knowing, the two ways to shorten one, and what happens when a name is already taken.",
        ],
    },
    {
        "version": "0.49.15",
        "title": "The handshake",
        "items": [
            "The app and the browser extension now check each other: an out-of-date copy says so on the spot and names which side to update, instead of failing one download at a time.",
            "A failed download offers Support info on its own row — versions and the last few failures, no token, cookies or links — and Settings → Advanced copies the same block.",
            "A download with no sound is caught from the file itself: one retry through the page when that can fix it, and a plain sentence on the card when it cannot.",
            "A job that cannot fit is refused before it starts, with the free space in the message, and a file shorter than its source says so.",
        ],
    },
    {
        "version": "0.49.14",
        "title": "The heading",
        "items": [
            "The play card's header on a desktop stops shoving itself apart: a long title shrinks and clamps to two lines instead of running off the card's left edge.",
            "Mark in, Mark out, Cut this take and Close keep their words on one line, however narrow the row gets.",
        ],
    },
]


def payload() -> dict:
    """What the UI's one-time card renders: the engine version + the notes."""
    return {"version": __version__, "entries": list(ENTRIES)}
