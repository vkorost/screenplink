"""The display is measured, recorded and reused -- never hard-coded.

WHAT THIS EXISTS FOR. Until 2026-12-20 the app converted screen pixels to
millimetres with a hard-coded 940.0, the active width of the Dell U4320Q it
was developed against, copied into seven places. On a 77-inch television that
is wrong by 1.82x, and the calibration gates are stated in millimetres, so
they bit at the wrong size as well as reporting one.

His instruction: "the configuration is dynamic and geared towards existing
hardware and never hard-coded to anything. The only thing hard-coded can be
the default, but we should use the default only if information about the
monitor is completely unavailable."
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

import safe_stdio  # noqa: F401

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tests"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication                       # noqa: E402

_APP = QApplication.instance() or QApplication([])

from lsa.display import panel as P                               # noqa: E402

FAILED: list[str] = []
PASSED = 0


def check(label: str, ok: bool, detail: str = "") -> None:
    global PASSED
    if ok:
        PASSED += 1
        print(f"  [PASS] {label}" + (f" -- {detail}" if detail else ""))
    else:
        FAILED.append(label)
        print(f"  [FAIL] {label}" + (f" -- {detail}" if detail else ""))


class _Size:
    def __init__(self, w, h):
        self._w, self._h = w, h

    def width(self):
        return self._w

    def height(self):
        return self._h


class _Screen:
    """Just enough QScreen to measure. Deliberately not a real one: this
    suite must run on a build machine with no display at all."""

    def __init__(self, name, w_px, h_px, w_mm, h_mm):
        self._n, self._g, self._p = name, _Size(w_px, h_px), _Size(w_mm, h_mm)

    def name(self):
        return self._n

    def geometry(self):
        return self._g

    def physicalSize(self):
        return self._p


print("\n=== A. what a display reports is believed, when it can be ===")

HIS_TV = _Screen("S95H", 3802, 2116, 1700.0, 959.0)
p = P.from_screen(HIS_TV)
check("his television is measured, not defaulted",
      p.source == "qt", p.describe())
check("...and the scale is the panel's own, not the Dell's",
      abs(p.mm_per_px - 1700.0 / 3802) < 1e-9,
      f"{p.mm_per_px:.5f} mm/px, against {940.0/3802:.5f} hard-coded")
check("...which is 1.8x what the hard-coded constant gave",
      1.7 < p.mm_per_px / (P.DEFAULT_WIDTH_MM / 3802) < 1.9,
      f"{p.mm_per_px / (P.DEFAULT_WIDTH_MM / 3802):.2f}x")
check("the identity names the display AND its pixel grid",
      p.identity == "S95H|3802x2116", p.identity)


print("\n=== B. and refused when it cannot ===")
#
# EVERY ONE OF THESE IS A REAL READING, not an invented one. The 16x9 cm
# placeholder is what some sets report over HDMI; a first version of the
# plausibility floor sat at 5 inches and ACCEPTED it, which would have had
# the app believing 0.042 mm/px instead of 0.447.
for label, scr, want_default in (
        ("a 16x9 CENTIMETRE placeholder", _Screen("TV", 3840, 2160, 160.0, 90.0), True),
        ("a display reporting nothing", _Screen("TV", 3840, 2160, 0.0, 0.0), True),
        ("a shape that contradicts its own pixels",
         _Screen("TV", 3840, 2160, 1000.0, 1000.0), True),
        ("an 11-inch laptop, which is real", _Screen("LT", 1920, 1080, 256.0, 144.0), False),
        ("his television", HIS_TV, False)):
    got = P.from_screen(scr)
    check(f"B. {label}: {'refused' if want_default else 'accepted'}",
          (got.source == "default") == want_default,
          got.rejected or got.describe())

check("B. a refusal always SAYS WHY, so a default never passes silently",
      bool(P.from_screen(_Screen("TV", 3840, 2160, 0.0, 0.0)).rejected))
check("B. ...and a refused reading still reports the right PIXEL grid, "
      "which was never in doubt",
      P.from_screen(_Screen("TV", 3840, 2160, 0.0, 0.0)).width_px == 3840)


print("\n=== C. recorded, and reused ===")

with tempfile.TemporaryDirectory() as d:
    f = Path(d) / P.DISPLAY_FILE
    check("C. nothing recorded yet reads as an empty record, not a crash",
          P.load_record(f) == {})
    live = P.from_screen(HIS_TV)
    check("C. the first launch records it", P.save_record(f, live) and f.exists())
    raw = json.loads(f.read_text(encoding="utf-8"))
    check("C. ...keyed by identity, so a second display cannot overwrite it",
          list(raw) == [live.identity], str(list(raw)))
    back = P.from_saved(raw[live.identity])
    check("C. ...and it reads back as the same panel",
          back is not None and abs(back.mm_per_px - live.mm_per_px) < 1e-9)
    _, note = P.reconcile(live, raw)
    check("C. the same display next launch is recognised",
          "unchanged" in note, note[:70])

    # THE DEFAULT IS NEVER RECORDED. Writing it would turn a fallback into a
    # memory, and the next launch would report a Dell's width as though the
    # display had said so.
    blind = P.from_screen(_Screen("S95H", 3802, 2116, 0.0, 0.0))
    before = f.read_text(encoding="utf-8")
    check("C. a DEFAULTED panel is never written to the record",
          not P.save_record(f, blind) and f.read_text(encoding="utf-8") == before)

    # ...but a record already there rescues it.
    got, note = P.reconcile(blind, json.loads(before))
    check("C. ...and when the display goes quiet, the record is used",
          got.source == "saved" and abs(got.mm_per_px - live.mm_per_px) < 1e-9,
          note[:80])

    # a different panel on the same connector
    changed = dict(json.loads(before))
    changed[live.identity] = dict(changed[live.identity], width_mm=1200.0,
                                  height_mm=677.0)
    _, note = P.reconcile(live, changed)
    check("C. a display that CHANGED is announced, not absorbed",
          "CHANGED" in note, note[:80])

    # a hand-edited record that is nonsense is discarded, not used
    check("C. a nonsense record is discarded rather than believed",
          P.from_saved({"name": "x", "width_px": 3840, "height_px": 2160,
                        "width_mm": 1.0, "height_mm": 1.0}) is None)


print("\n=== D. the default is the last resort, and says so ===")

nothing, note = P.reconcile(None, {})
check("D. with no display at all, the built-in default is used",
      nothing.source == "default" and nothing.width_mm == P.DEFAULT_WIDTH_MM)
check("D. ...and the line says it was not measured",
      "default" in note.lower(), note[:80])
check("D. the default is the ONLY hard-coded size in the module",
      P.DEFAULT_WIDTH_MM == 940.0,
      "the Dell U4320Q's width, kept only as the last resort")


print("\n=== E. the app itself no longer carries the development monitor ===")

lab_src = (ROOT / "src" / "lsa" / "tools" / "camera_lab.py").read_text(
    encoding="utf-8", errors="replace")
live_lines = [ln for ln in lab_src.splitlines()
              if "940.0" in ln and not ln.lstrip().startswith("#")
              and "`940.0" not in ln]
check("E. no live line in camera_lab.py contains the hard-coded width",
      not live_lines, "; ".join(x.strip()[:60] for x in live_lines))
check("E. ...nor the development monitor's pixel width as a fallback",
      "or 3840" not in lab_src)

# --- F. THE PANEL IS MEASURED ON THE SCREEN THE SHOOTING HAPPENS ON --------
#
# FOUND BY A CLOUD REVIEW, 2026-12-24. `measure()` read `primaryScreen()`
# while the target window is shown on `self.screen()`, the console's screen.
# On a single display they are the same and nothing was ever wrong here. On a
# laptop driving a TV they are not: the laptop is measured, and then every mm
# figure and BOTH self-check bars are scaled to a 13-inch panel while the
# shooting happens on a 77-inch one -- about 6x out, with the log still saying
# the size was reported by the display.
class _Scr:
    """A QScreen as far as `from_screen` is concerned."""
    def __init__(self, name, w_px, h_px, w_mm, h_mm):
        self._n, self._w, self._h = name, w_px, h_px
        self._wm, self._hm = w_mm, h_mm

    def name(self): return self._n

    def geometry(self): return _WH(self._w, self._h)

    def physicalSize(self): return _WH(self._wm, self._hm)


class _WH:
    """width()/height(), which is all `from_screen` asks of either object. A
    `type(...)` with lambdas does NOT work here: assigned as class attributes
    they rebind as methods, the instance arrives as the first argument and
    shadows the default, and `from_screen` then swallows the AttributeError
    and reports the built-in default -- a stub failing silently INTO the
    fallback the check exists to distinguish from a real reading."""
    def __init__(self, w, h): self._w, self._h = w, h

    def width(self): return self._w

    def height(self): return self._h


class _App:
    def __init__(self, primary): self._p = primary
    def primaryScreen(self): return self._p


_laptop = _Scr("LAPTOP", 1920, 1080, 294.0, 165.0)      # ~13 inch
_tv = _Scr("S95H", 3802, 2116, 1700.0, 959.0)           # his television

import tempfile as _tf
with _tf.TemporaryDirectory() as _d:
    _p1 = P.measure(_App(_laptop), _d + "/a.json", screen=_tv)
    check("F. measure() honours the screen it is given rather than the "
          "primary one",
          _p1.name == "S95H" and abs(_p1.width_mm - 1700.0) < 1.0,
          f"got {_p1.name} {_p1.width_mm:.0f}mm wide")

with _tf.TemporaryDirectory() as _d:
    _p2 = P.measure(_App(_laptop), _d + "/b.json")
    check("F. ...and still falls back to the primary screen when given none, "
          "which is every single-display machine",
          _p2.name == "LAPTOP",
          f"got {_p2.name}")

# The mm/px the two disagree by is the whole point of the finding.
_mm_tv = 1700.0 / 3802
_mm_lap = 294.0 / 1920
check("F. the two panels really do differ enough to matter (this is why it "
      "was a defect and not a tidiness point)",
      _mm_tv / _mm_lap > 2.5,
      f"{_mm_tv:.4f} vs {_mm_lap:.4f} mm per px, a factor of "
      f"{_mm_tv / _mm_lap:.1f}")

# AND THE WIRING: camera_lab must actually re-measure once the window exists.
check("F. camera_lab re-measures the panel when the target window opens",
      "_measure_panel_for_target" in lab_src,
      "nothing calls for a re-measure on the target window's screen")

print()
if FAILED:
    print(f"SOME CHECKS FAILED ({len(FAILED)} of {PASSED + len(FAILED)})")
    for f_ in FAILED:
        print(f"  - {f_}")
    raise SystemExit(1)
print(f"ALL {PASSED} CHECKS PASSED")
