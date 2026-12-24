"""What display is this, and how big is it really.

WHY THIS EXISTS. Until 2026-12-20 the app converted screen pixels to
millimetres with a hard-coded `940.0` -- the active width of the Dell U4320Q
that it was developed against -- copied into six places. Run on a 77-inch
television that constant is wrong by 1.82x, so every millimetre the app
printed was a little over half its true size, and the calibration gates,
which are stated in millimetres, bit at the wrong place.

His instruction, that evening:

    "it is not about inches, millimeters, or pixels. It is about dynamic
    configuration based on the monitor available. The monitor parameters need
    to be recorded in the configuration and calculated based on what is
    found... the configuration is dynamic and geared towards existing
    hardware and never hard-coded to anything. The only thing hard-coded can
    be the default, but we should use the default only if information about
    the monitor is completely unavailable."

So: ASK, CHECK, RECORD, REUSE, and fall back only when there is nothing to
ask -- saying so out loud when that happens.

WHERE THE ANSWER COMES FROM, and why it is not EDID.

The obvious route is the display's EDID, and it was measured first. His
television reports its size TWICE and the two disagree by ten per cent:

    detailed timing block (bytes 66-68)   1872 x 1053 mm   84.6 inch   WRONG
    basic cm fields       (bytes 21-22)   1700 x  970 mm   77.1 inch   right

and the wrong one looks MORE plausible, because 1872/1053 is exactly 16:9
while the correct 1700/970 is 1.753, the centimetre fields being rounded to
whole centimetres. A program choosing between them on aspect alone picks the
wrong one.

Qt has already done that work. `QScreen.physicalSize()` returns 1700 x 959 mm
on the same panel -- 76.8 inch against a real 77 -- so it is both correct and
free, and it is not Windows-only. The EDID route is kept in the project
record rather than in the code.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, asdict

#: The LAST RESORT, and nothing else. The Dell U4320Q's active width, which
#: used to be the only answer this app had. It is used when the platform
#: reports no physical size at all, and `Panel.source` then says "default" so
#: the log can admit it rather than implying a measurement.
DEFAULT_WIDTH_MM = 940.0

#: A reported size is rejected if its shape disagrees with the pixel grid by
#: more than this. A panel's pixels are square to well inside 5%; a reading
#: further out than that is a placeholder, not a measurement. Measured on his
#: television: physical 1700/959 = 1.773 against pixels 3802/2116 = 1.797, a
#: 1.4% disagreement, so a 5% bar accepts the true reading comfortably and
#: still refuses the 16x9 cm placeholder some sets report.
ASPECT_TOLERANCE = 0.05

#: These exist to catch a zero or a placeholder, not to have an opinion about
#: anybody's screen.
#:
#: THE FLOOR IS FITTED TO A REAL PLACEHOLDER, not guessed. Some displays
#: report their size as exactly 16 x 9 CENTIMETRES, which reads as a 7.2 inch
#: panel; a first attempt at 5.0 accepted it, and the app would then have
#: believed 0.042 mm/px instead of 0.447 -- out by a factor of ten. The
#: smallest screen anything could really be played on is a small laptop at
#: about 11 inches, so 10.0 separates the two cleanly and refuses nothing
#: real.
MIN_DIAGONAL_IN = 10.0
MAX_DIAGONAL_IN = 200.0

#: WHAT THIS CANNOT SEE, stated next to what it can.
#:
#: A plausible-but-wrong size passes. His television's own EDID carries
#: 1872 x 1053 mm in one block, which is a flawless 84.6 inch 16:9 panel and
#: nothing here could refuse it -- it is simply not the panel. That reading
#: never arrives because Qt chooses between the EDID blocks before this code
#: sees anything, and Qt chose correctly on the one display measured. If a
#: platform ever hands over the wrong block, these checks will pass it, and
#: the only guard left is the one that follows: a mapping fitted against a
#: wrong scale still measures its own held-out error in PIXELS.


@dataclass(frozen=True)
class Panel:
    """One display, measured. Immutable: it describes what was found."""

    name: str
    width_px: int
    height_px: int
    width_mm: float
    height_mm: float
    #: "qt" when the platform reported it, "saved" when it came from the
    #: config written by an earlier launch, "default" when nothing could be
    #: read and `DEFAULT_WIDTH_MM` was used.
    source: str
    #: Why a reported size was refused, when one was. Empty when nothing was.
    rejected: str = ""

    @property
    def mm_per_px(self) -> float:
        return self.width_mm / self.width_px if self.width_px else 0.0

    @property
    def diagonal_in(self) -> float:
        return math.hypot(self.width_mm, self.height_mm) / 25.4

    @property
    def identity(self) -> str:
        """What makes this the SAME display next launch.

        The name and the pixel grid together. The name alone is not enough --
        two identical monitors report the same one -- and the grid alone
        changes when Windows is asked to scale. Neither is a serial number,
        and this does not need to be one: being wrong costs a re-measurement,
        not a wrong answer, because everything derived from it is checked.
        """
        return f"{self.name}|{self.width_px}x{self.height_px}"

    def describe(self) -> str:
        how = {"qt": "reported by the display",
               "saved": "from the saved configuration",
               "default": "NOT MEASURED, falling back to the built-in default"}
        note = f" ({self.rejected})" if self.rejected else ""
        return (f"{self.name}: {self.width_px}x{self.height_px} px, "
                f"{self.width_mm:.0f}x{self.height_mm:.0f} mm, "
                f"{self.diagonal_in:.1f} inch, {self.mm_per_px:.4f} mm/px "
                f"-- {how.get(self.source, self.source)}{note}")

    def as_dict(self) -> dict:
        d = asdict(self)
        # Derived, written for a human reading the file. Never read back:
        # `mm_per_px` and the diagonal are recomputed from the dimensions, so
        # a hand-edited file cannot make them disagree with each other.
        d["diagonal_in"] = round(self.diagonal_in, 2)
        d["mm_per_px"] = round(self.mm_per_px, 5)
        return d


def _plausible(w_mm: float, h_mm: float, w_px: int, h_px: int) -> str:
    """Empty when the reported size can be believed, else why it cannot."""
    if not (w_mm > 0 and h_mm > 0):
        return "the display reports no physical size"
    diag = math.hypot(w_mm, h_mm) / 25.4
    if not (MIN_DIAGONAL_IN <= diag <= MAX_DIAGONAL_IN):
        return (f"the reported size is {diag:.1f} inch, outside "
                f"{MIN_DIAGONAL_IN:.0f}-{MAX_DIAGONAL_IN:.0f}")
    if w_px > 0 and h_px > 0:
        want = w_px / h_px
        got = w_mm / h_mm
        if abs(got - want) / want > ASPECT_TOLERANCE:
            return (f"its shape {got:.3f} disagrees with its pixels "
                    f"{want:.3f} by more than "
                    f"{ASPECT_TOLERANCE * 100:.0f}%")
    return ""


def from_screen(screen) -> Panel:
    """Measure a `QScreen`. Never raises: a panel is always returned."""
    try:
        name = str(screen.name() or "display")
        geo = screen.geometry()
        w_px, h_px = int(geo.width()), int(geo.height())
        size = screen.physicalSize()
        w_mm, h_mm = float(size.width()), float(size.height())
    except Exception:                                        # noqa: BLE001
        return Panel("display", 0, 0, DEFAULT_WIDTH_MM, 0.0, "default",
                     "the display could not be read at all")

    why = _plausible(w_mm, h_mm, w_px, h_px)
    if why:
        # THE DEFAULT IS A WIDTH, so the height is derived from the pixel
        # grid rather than invented: a made-up height would give a made-up
        # diagonal, and this object is read by things that report it.
        h_default = (DEFAULT_WIDTH_MM * h_px / w_px) if w_px else 0.0
        return Panel(name, w_px, h_px, DEFAULT_WIDTH_MM, h_default,
                     "default", why)
    return Panel(name, w_px, h_px, w_mm, h_mm, "qt")


def from_saved(raw: dict) -> "Panel | None":
    """Rebuild a panel from the config, or None if the record is unusable."""
    try:
        w_px, h_px = int(raw["width_px"]), int(raw["height_px"])
        w_mm, h_mm = float(raw["width_mm"]), float(raw["height_mm"])
        name = str(raw.get("name") or "display")
    except (KeyError, TypeError, ValueError):
        return None
    # A SAVED RECORD IS CHECKED, NOT TRUSTED. The file is editable and it
    # outlives the hardware; a record that fails the same test a live reading
    # must pass is discarded rather than used.
    if _plausible(w_mm, h_mm, w_px, h_px):
        return None
    return Panel(name, w_px, h_px, w_mm, h_mm, "saved")


# ---------------------------------------------------------------------------
# Recording it, and reusing it
# ---------------------------------------------------------------------------
#
# His instruction: "The monitor parameters need to be recorded in the
# configuration and calculated based on what is found. And then the program
# starts next time. If the monitor is the same, maybe you don't need to
# repeat all the calculation."
#
# WHAT IS WORTH REUSING, AND WHAT IS NOT. Being honest about this matters
# more than the caching does:
#
#   the panel's size      reading it from Qt costs microseconds, so the
#                         record is NOT a speed optimisation. It is kept for
#                         three other reasons, each of which earns it: it is
#                         a RECORD a person can read, it is a FALLBACK if the
#                         platform ever stops answering, and it is how the
#                         app can SAY that the display changed.
#
#   the camera mapping    never reused across a change of display, and in
#                         practice not across sessions either -- the camera
#                         moves. Measured 2026-12-20: between two evenings
#                         the camera shifted about 160 px in its own frame
#                         with nobody touching the software, and the app's
#                         own outline check caught it at 112 px against a
#                         60 px tolerance. A mapping is about where the
#                         camera is, not about what the screen is.
#
# So this stores what the screen IS, and deliberately does not store what was
# derived from where the camera was.

DISPLAY_FILE = "display.json"


def load_record(path) -> dict:
    """Every display this machine has recorded, by identity. Never raises."""
    try:
        import json
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except Exception:                                        # noqa: BLE001
        return {}


def reconcile(live: "Panel | None", record: dict) -> "tuple[Panel, str]":
    """Settle on one panel, and say in one line what happened.

    `live` is what the platform reports now, or None when it could not be
    asked. `record` is `load_record`'s dictionary.

    The live reading WINS whenever it is believable, because the hardware is
    the authority and a stored value is only ever a memory of it. The record
    is consulted when the live reading was refused, and the built-in default
    is reached for only when both fail.
    """
    if live is not None and live.source == "qt":
        was = from_saved(record.get(live.identity) or {})
        if was is None:
            return live, f"display measured and recorded: {live.describe()}"
        if (abs(was.width_mm - live.width_mm) > 1.0
                or abs(was.height_mm - live.height_mm) > 1.0):
            return live, (f"THE DISPLAY CHANGED. Recorded "
                          f"{was.width_mm:.0f}x{was.height_mm:.0f} mm, now "
                          f"{live.width_mm:.0f}x{live.height_mm:.0f} mm. "
                          f"Using what is there now.")
        return live, f"display unchanged since last launch: {live.describe()}"

    # The live reading was refused, or there was none.
    why = (live.rejected if live is not None else "no display was readable")
    for ident, raw in sorted(record.items()):
        was = from_saved(raw)
        if was is not None and live is not None and ident == live.identity:
            return was, (f"the display did not report a usable size ({why}), "
                         f"so the recorded one is used: {was.describe()}")
    if live is not None:
        return live, (f"THE DISPLAY REPORTS NO USABLE SIZE ({why}) and none "
                      f"is recorded for it, so the built-in default is in "
                      f"use: {live.describe()}")
    return (Panel("display", 0, 0, DEFAULT_WIDTH_MM, 0.0, "default", why),
            f"no display could be read ({why}); the built-in default is in use")


def save_record(path, panel: "Panel") -> bool:
    """Record this panel, keyed by its identity. True if it landed.

    ATOMICALLY, through `lsa.atomic`, like every other file this app owns. A
    half-written display.json would be read back as "no record", which is
    survivable -- but the same function writes the settings and the
    calibration, and having one way to write a config file is worth more than
    the twenty lines it saves.

    A panel that was never measured is NOT recorded. Writing the built-in
    default into the file would turn a fallback into a memory, and the next
    launch would then report a Dell's width as though the display had said
    so. The whole point of this module is that the default announces itself
    every time it is used.
    """
    if panel is None or panel.source == "default":
        return False
    from ..atomic import write_json_atomic
    from pathlib import Path
    path = Path(path)
    record = load_record(path)
    record[panel.identity] = panel.as_dict()
    return write_json_atomic(path, record)


def measure(app, where, log=None, screen=None) -> "Panel":
    """The one call the app makes: measure, reconcile, record, report.

    `app` is the QApplication (or anything with `.primaryScreen()`).

    `screen` is the QScreen to measure, and it should be the one the TARGET
    WINDOW is on. Omitted, the primary screen is used, which is right on a
    single-display machine and wrong on any other: a laptop driving a TV
    measures the laptop, and then every millimetre figure and both self-check
    bars are scaled to a 13-inch panel while the shooting happens on a 77-inch
    one, about 6x out, with the log still saying the size was "reported by the
    display". Found by a cloud review, 2026-12-24.

    `where` is the record FILE, or the directory holding it. A file, so the
    caller can redirect it -- the app passes `camera_lab.DISPLAY_PATH`, which
    honours `LSA_DISPLAY`, so the test harness points every suite at a copy
    and cannot touch his. A directory still works, for anything that would
    rather not know the file name.

    `log` is called once with a single line saying what happened, which is
    how the built-in default announces itself rather than passing silently.
    """
    from pathlib import Path
    path = Path(where)
    if path.is_dir() or not path.suffix:
        path = path / DISPLAY_FILE
    live = None
    try:
        if screen is None:
            screen = app.primaryScreen() if app is not None else None
        if screen is not None:
            live = from_screen(screen)
    except Exception:                                        # noqa: BLE001
        live = None
    panel, note = reconcile(live, load_record(path))
    if log is not None:
        try:
            log(note)
        except Exception:                                    # noqa: BLE001
            pass
    save_record(path, panel)
    return panel
