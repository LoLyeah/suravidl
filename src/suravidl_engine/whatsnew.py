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
    {
        "version": "0.49.13",
        "title": "The take",
        "items": [
            "On a phone the play sheet stops fighting itself: a long title clamps to two lines, and Mark in, Mark out, Cut this take and Close sit in a tidy two-by-two instead of one squeezed row.",
            "The picture is capped a little shorter on a phone so the controls above it stay on screen with it.",
        ],
    },
    {
        "version": "0.49.12",
        "title": "The handle",
        "items": [
            "Settings → Media has a File name length choice now: Short, Standard, Long or No limit. The title is cut by characters people can see, never through the middle of a CJK character or an emoji.",
            "A title that is only a long token — the wall of letters some sites hand back — is replaced with who posted it and the date, so the file is readable in Finder and sorts by time.",
            "The video's own id still rides at the end of the name, so two downloads never overwrite each other.",
        ],
    },
    {
        "version": "0.49.11",
        "title": "The match",
        "items": [
            "Settings → Authentication → Browser cookies can now be set to auto-detect: the app looks at the browsers on this machine and picks the one actually signed in to the site, not just any browser that holds a cookie for it.",
            "The choice is made per download and follows the session: a browser you sign out of stops being picked, one you sign into starts.",
            "When nothing is signed in anywhere, the download says so plainly instead of failing later as a stranger.",
        ],
    },
    {
        "version": "0.49.10",
        "title": "The soundtrack",
        "items": [
            "A video sent from the browser extension now arrives with its sound: the page serves picture and audio as two files, and the app joins them into one before the download lands.",
            "The join copies the streams — nothing is re-encoded — so the file is the one the site served, only whole.",
            "Without ffmpeg the picture still downloads, and the card says the sound was not joined and that Settings can fetch ffmpeg in one click.",
        ],
    },
    {
        "version": "0.49.9",
        "title": "The formality",
        "items": [
            "Download now and START wait for a probe of that exact link: a URL says nothing about whether it can be downloaded, and a live button on an unreadable one only makes a job that fails.",
            "A probe that finally reads a link lifts an earlier refusal — re-probing the same URL used to leave the buttons dead.",
            "A failure only the browser can solve no longer offers Retry, which would fail the same way; on the phone it offers the browser instead.",
        ],
    },
    {
        "version": "0.49.8",
        "title": "The dead end",
        "items": [
            "The gate reads the verdict now, not one spelling of it: whenever the probe sends you to the browser, Download now and START are off for that link.",
            "The Reddit /s/ sentence can appear now: the probe asked the error explainer without the link, so that arm could never match.",
        ],
    },
]


def payload() -> dict:
    """What the UI's one-time card renders: the engine version + the notes."""
    return {"version": __version__, "entries": list(ENTRIES)}
