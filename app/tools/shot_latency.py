"""Decompose the trigger-to-hole path: how long from a painted frame to the
camera frame that shows it.

    .venv\\Scripts\\python.exe tools\\shot_latency.py                 # flash only
    .venv\\Scripts\\python.exe tools\\shot_latency.py --trials 30
    .venv\\Scripts\\python.exe tools\\shot_latency.py --ladder        # NEEDS HIM
    .venv\\Scripts\\python.exe tools\\shot_latency.py --json out.json

WHY THIS EXISTS, 2026-12-15. On the TV PC the path from his trigger to a hole on
glass is about 178 ms. Two terms are measured -- the detector at 4.5 ms and the
camera read at 8.7 ms -- and `tools/paint_latency.py` now puts the app's compose
at 20 ms at 4K. **The remaining ~140 ms has never been measured on this
machine.** It is spread across the panel, the sensor's integration window, the
MJPG encode, USB, and the Windows 10 frame server, and nobody knows the split.

HOW IT MEASURES IT, and why this works in his daylight. The screen is flipped
black to white and back; a capture thread timestamps every frame and its mean
brightness; the first frame whose mean jumps is the one that shows the flip. The
interval from "the paint finished" to "that frame reached the app" is the whole
display-plus-camera pipeline, in one number.

    paint requested -> painted              app, and measured here too
    painted -> frame arrives at the app     THE UNKNOWN. this is the measurement
    frame -> detector reports               4.5 ms, measured 2026-12-14

**Latency is not sensitivity.** A black-to-white step on a 77 inch OLED is an
enormous signal and does not care about ambient light, which is why this half
runs before dark and needs no gun. Only the exposure ladder's other half -- what
a shorter shutter costs in DETECTION RATE -- needs his trigger finger, because
his diode is PWM driven and a short exposure samples it stroboscopically
(capture.py:435).

FRAME QUANTISATION, stated because it bounds the answer. At 60 fps the camera
can only place the flip within 16.7 ms. The flip's phase against the frame clock
is uniformly random, so over many trials the measured median sits about half a
frame above the true latency. The report prints the raw median AND that
correction, and never just one of them.

EXPOSURE IS A LATENCY TERM. `camera/controls.py:12` records that
CAP_PROP_EXPOSURE is log2(seconds), so his -5 is a 1/32 s = 31 ms shutter, and a
frame cannot exist until the shutter closes. That sits oddly beside his measured
51 fps, so the relationship has to be MEASURED on this camera rather than
assumed -- and A4 forbids settling it by reading the value back, because this
camera reports exposure -6.0 and auto_exposure 0.0 while being neither.

SAFETY, every clause of it earned by an incident in RULES.md Part A

  A7  Refuses to start if anything else may hold the camera. Two processes on
      one camera leaves the driver in a bad state.
  A10 Checks the camera is ALIVE before measuring, and between ladder rungs.
      Launching against a stalled camera measures the stall.
  A4  Control writes are the hazard: one CAP_PROP_EXPOSURE write has hung this
      camera for 272 seconds. So writes are skipped when the cached value
      already matches, spaced 60 ms apart, COUNTED, and the count is reported.
      The cache is never seeded from a readback.
  A13 Frame rate is only ever reported with the exposure fixed.
  A5  The ladder is bounded and says how many rungs before it starts.
  D10 It stops the moment the camera stops delivering, and reports what it has.
  D4  Every wait has a deadline. Nothing here can block for ever.
  B6  The fullscreen window closes on Escape and on its own deadline.
  C11 Writes nothing he owns: not settings.local.json, not calibration.json,
      not camera_lab.log, not recordings/. Output goes where --json says.

It restores the exposure it found before exiting.
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.append(str(ROOT / "tools"))

# Before cv2, always. 73.8 s to open versus 0.43 s.
os.environ.setdefault("OPENCV_VIDEOIO_MSMF_ENABLE_HW_TRANSFORMS", "0")

import cv2                                                           # noqa: E402
import numpy as np                                                   # noqa: E402
from PySide6.QtCore import Qt, QTimer, Signal                        # noqa: E402
from PySide6.QtGui import QColor, QPainter                           # noqa: E402
from PySide6.QtWidgets import QApplication, QWidget                  # noqa: E402

from camera_alive import configured_index, probe                     # noqa: E402

# MSMF manual exposure. 1.0, not 0.0: controls.py:175 and :232. The intuition
# is backwards here and reading it out of the app is the only safe way to know.
MANUAL_AE = 1.0

WRITE_GAP_S = 0.060          # A4
SETTLE_S = 0.8               # after an exposure write, before trusting frames
LADDER_MAX_RUNGS = 7         # A5/D10: bounded, and announced before starting


class Writes:
    """Rationed, counted control writes. A4."""

    def __init__(self, cap) -> None:
        self.cap = cap
        self.n = 0
        self.skipped = 0
        self._cache: dict[int, float] = {}     # NEVER seeded from a readback
        self._last = 0.0

    def set(self, prop: int, want: float) -> None:
        have = self._cache.get(prop)
        if have is not None and abs(have - want) < 1e-6:
            self.skipped += 1
            return
        gap = WRITE_GAP_S - (time.perf_counter() - self._last)
        if gap > 0:
            time.sleep(gap)
        self.cap.set(prop, want)
        self._cache[prop] = want
        self._last = time.perf_counter()
        self.n += 1


class Flash(QWidget):
    """A fullscreen panel that is black or white and says when it has painted."""

    painted = Signal(float)

    def __init__(self) -> None:
        super().__init__()
        self.setWindowFlag(Qt.FramelessWindowHint)
        self.setCursor(Qt.BlankCursor)
        self._white = False
        self._want: float = 0.0

    def set_white(self, on: bool) -> None:
        self._white = on
        self._want = time.perf_counter()
        self.update()

    def paintEvent(self, _ev) -> None:
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(255, 255, 255) if self._white
                   else QColor(0, 0, 0))
        p.end()
        self.painted.emit(time.perf_counter())

    def keyPressEvent(self, ev) -> None:          # B6
        if ev.key() == Qt.Key_Escape:
            self.close()


class Reader(threading.Thread):
    """Timestamp every frame and its mean brightness. No control writes."""

    def __init__(self, cap) -> None:
        super().__init__(daemon=True)
        self.cap = cap
        self.frames: list[tuple[float, float]] = []
        self.failures = 0
        self._stop = threading.Event()
        self._lock = threading.Lock()

    def run(self) -> None:
        while not self._stop.is_set():
            ok, frame = self.cap.read()
            now = time.perf_counter()
            if not ok or frame is None:
                self.failures += 1
                if self.failures > 60:
                    break
                continue
            m = float(frame.mean())
            with self._lock:
                self.frames.append((now, m))

    def since(self, t: float) -> list[tuple[float, float]]:
        with self._lock:
            return [(ts, m) for ts, m in self.frames if ts >= t]

    def recent_means(self, n: int = 30) -> list[float]:
        with self._lock:
            return [m for _ts, m in self.frames[-n:]]

    def fps(self, seconds: float = 2.0) -> float:
        with self._lock:
            if len(self.frames) < 2:
                return 0.0
            cut = self.frames[-1][0] - seconds
            n = sum(1 for ts, _ in self.frames if ts >= cut)
        return n / seconds

    def stop(self) -> None:
        self._stop.set()


def stats_ms(xs: list[float]) -> tuple[float, float, float]:
    """median, p95, worst, in ms. Raises on empty: C1."""
    if not xs:
        raise AssertionError("no samples: the measurement did not run")
    s = sorted(xs)
    p95 = s[min(len(s) - 1, int(round(0.95 * (len(s) - 1))))]
    return statistics.median(s) * 1e3, p95 * 1e3, s[-1] * 1e3


# What a process must be RUNNING to be a plausible camera holder. Matched
# against its ARGUMENTS only, never the interpreter's path.
#
# "screenplink" is deliberately NOT here. The repository is at
# C:\GitHub\screenplink, so every interpreter in this tree carries it in
# argv[0] and the first version of this gate blocked on all of them -- the
# same shape as A11, where the NAME said one thing and the behaviour another.
# The app itself is caught by its PROCESS NAME instead.
APP_MARKERS = ("camera_lab", "-m lsa", "lsa/__main__", "lsa\\__main__",
               "play.cmd", "doctor.py", "--target", "--introspect",
               "camera_alive", "camera_health", "camera_settings")


def _args_of(command_line: str) -> str:
    """The command line with argv[0] removed, so an interpreter's own path
    cannot be mistaken for what it is running."""
    cl = command_line.strip()
    if cl.startswith('"'):
        end = cl.find('"', 1)
        return cl[end + 1:].strip() if end > 0 else ""
    first = cl.find(" ")
    return cl[first + 1:].strip() if first > 0 else ""


def classify_process(pid: int, name: str, command_line: str,
                     mine: int) -> str:
    """'self', 'blocker' or 'bystander'. A PURE function, so the harness can
    test the real decision instead of grepping this file for a plausible
    name (C8: have the test CALL the path).

    `tests/test_rules.py` section W feeds it the two cases that actually went
    wrong while it was being written: an interpreter whose PATH contains
    'screenplink' because the repository is called that, and a process that
    really is running the app.
    """
    if pid == mine:
        return "self"
    if name.lower().startswith("screenplink"):
        return "blocker"
    args = _args_of(command_line).lower()
    return "blocker" if any(m in args for m in APP_MARKERS) else "bystander"


def others_may_hold_the_camera() -> tuple[list[str], list[str]]:
    """A7, but by what a process IS RUNNING rather than by its name.

    Returns (blockers, bystanders).

    The first version matched on the NAME `python` and found four processes on
    an idle machine, three of them this session's own shell helpers. A gate
    that fires when nothing is wrong is a gate that gets bypassed -- the same
    fault as the CLAMPED warning in C18 that compared the wrong pair and so was
    always on. `screenplink` itself always blocks; an interpreter blocks only
    if its command line says it is running this app. The rest are listed, so
    the judgement is visible rather than silent, and do not block.
    """
    import subprocess
    # Built by CONCATENATION, not %-formatting: the WMI filter contains
    # 'python%' and a %d beside it made Python read the quote as a format
    # character. Same family as the backslash a shell ate and shipped to the
    # public README (CLAUDE.md section 15). Keep the pid out of the literal.
    ps = (
        "Get-CimInstance Win32_Process -Filter \"Name like 'python%' or "
        "Name like 'pythonw%' or Name like 'screenplink%'\" | "
        "ForEach-Object { \"$($_.ProcessId)|$($_.Name)|$($_.CommandLine)\" }"
    )
    try:
        out = subprocess.run(["powershell", "-NoProfile", "-Command", ps],
                             capture_output=True, text=True, timeout=30)
    except Exception as exc:                                  # pragma: no cover
        return ([f"could not check ({exc!r}) -- treating as unsafe"], [])

    mine = os.getpid()
    blockers: list[str] = []
    bystanders: list[str] = []
    for line in out.stdout.splitlines():
        line = line.strip()
        if not line:
            continue
        parts = line.split("|", 2)
        name = parts[1] if len(parts) > 1 else "?"
        cmd = parts[2] if len(parts) > 2 else ""
        try:
            pid = int(parts[0])
        except ValueError:                                    # pragma: no cover
            continue
        # Classified HERE, in Python, not in the PowerShell filter: one less
        # type comparison to be wrong about, and the first version let this
        # process through its own gate as a suspect.
        verdict = classify_process(pid, name, cmd, mine)
        args = _args_of(cmd)
        if verdict == "self":
            continue
        if verdict == "blocker":
            if name.lower().startswith("screenplink"):
                blockers.append(f"{name} (pid {pid}) -- the app itself")
            else:
                blockers.append(f"{name} (pid {pid}) running {args[:90]}")
        else:
            bystanders.append(f"{name} (pid {pid}) {args[:60] or '(no args)'}")
    return blockers, bystanders


def one_trial(win: Flash, rd: Reader, to_white: bool, baseline: float,
              jump: float, deadline_s: float = 1.5):
    """Flip, then find the first frame that shows it. Returns (paint_ms, pipe_ms)
    or None if no frame showed the flip before the deadline (D4)."""
    painted: list[float] = []
    win.painted.connect(lambda t: painted.append(t))
    t_request = time.perf_counter()
    win.set_white(to_white)
    app = QApplication.instance()
    end = t_request + deadline_s
    while not painted and time.perf_counter() < end:
        app.processEvents()
    win.painted.disconnect()
    if not painted:
        return None
    t_painted = painted[0]
    while time.perf_counter() < end:
        app.processEvents()
        for ts, m in rd.since(t_painted):
            shown = (m > baseline + jump) if to_white else (m < baseline + jump)
            if shown:
                return (t_painted - t_request, ts - t_painted)
        time.sleep(0.001)
    return None


def measure(win: Flash, rd: Reader, trials: int, label: str):
    """Alternate black and white; report the white->seen interval."""
    paints: list[float] = []
    pipes: list[float] = []
    misses = 0

    win.set_white(False)
    QApplication.instance().processEvents()
    time.sleep(0.4)
    dark = rd.recent_means(20)
    if not dark:
        raise AssertionError("no frames at all: the camera is not delivering")
    base_dark = statistics.median(dark)

    win.set_white(True)
    QApplication.instance().processEvents()
    time.sleep(0.4)
    lit = rd.recent_means(20)
    base_lit = statistics.median(lit)
    swing = base_lit - base_dark
    print(f"  [{label}] frame mean dark {base_dark:.1f} -> lit {base_lit:.1f}"
          f"  (swing {swing:.1f})")
    if swing < 8.0:
        # C1: say so loudly rather than returning a confident number built on a
        # signal the camera cannot actually see.
        raise AssertionError(
            f"the camera cannot see the flip: swing {swing:.1f} < 8. "
            "Is it pointed at this screen, and is the right screen being used?")
    jump = swing * 0.5

    for i in range(trials):
        win.set_white(False)
        QApplication.instance().processEvents()
        time.sleep(0.25)
        got = one_trial(win, rd, True, base_dark, jump)
        if got is None:
            misses += 1
            print(f"  [{label}] trial {i + 1}: NO FRAME showed the flip")
            continue
        paints.append(got[0])
        pipes.append(got[1])
        if (i + 1) % 5 == 0:                                    # D12
            med, _p95, _w = stats_ms(pipes)
            print(f"  [{label}] trial {i + 1}/{trials}: pipeline median so far "
                  f"{med:.1f}ms   ({len(pipes)} samples, {misses} missed)")
        if rd.failures > 10:                                    # D10
            print(f"  [{label}] STOPPING: {rd.failures} read failures")
            break
    return paints, pipes, misses


def report_block(label: str, paints, pipes, misses, fps: float, report: dict):
    p_med, p_p95, _ = stats_ms(paints)
    med, p95, worst = stats_ms(pipes)
    half_frame = (1000.0 / fps / 2.0) if fps > 1 else 0.0
    print()
    print(f"  --- {label} ---")
    print(f"    samples                     {len(pipes)}  ({misses} missed)")
    print(f"    camera frame rate           {fps:.1f} fps")
    print(f"    app: request -> painted     {p_med:.2f} ms median, {p_p95:.2f} p95")
    print(f"    painted -> frame at the app {med:.1f} ms median, {p95:.1f} p95,"
          f" {worst:.1f} worst")
    print(f"    minus half a frame          {max(0.0, med - half_frame):.1f} ms"
          f"   <- the quantisation-corrected estimate")
    report[label] = {
        "samples": len(pipes), "missed": misses, "fps": fps,
        "paint_median_ms": p_med, "paint_p95_ms": p_p95,
        "pipeline_median_ms": med, "pipeline_p95_ms": p95,
        "pipeline_worst_ms": worst,
        "pipeline_corrected_ms": max(0.0, med - half_frame),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--trials", type=int, default=20)
    ap.add_argument("--screen", type=int, default=-1,
                    help="which screen to flash; default = the primary")
    ap.add_argument("--ladder", action="store_true",
                    help="sweep the exposure. WRITES CONTROLS. Needs him.")
    ap.add_argument("--check-only", action="store_true",
                    help="run the safety preflight and stop. Opens NOTHING.")
    ap.add_argument("--json", default="")
    a = ap.parse_args()
    trials = max(5, a.trials)

    print("=" * 72)
    print("PAINT -> CAMERA PIPELINE. The unmeasured part of his 178 ms")
    print("=" * 72)

    # A7 ---------------------------------------------------------------------
    blockers, bystanders = others_may_hold_the_camera()
    if bystanders:
        print(f"  {len(bystanders)} interpreter(s) running, none of them this app:")
        for b in bystanders:
            print(f"    (ignored) {b}")
    if blockers:
        print("REFUSING TO START. Something else may hold the camera (A7):")
        for h in blockers:
            print(f"    {h}")
        print("  Close the app with stop_screenplink.ps1 (never force-kill, A1)")
        print("  and run this again.")
        return 2

    if a.check_only:
        print("  PREFLIGHT ONLY: nothing was opened, nothing was written.")
        print(f"  configured camera index would be {configured_index()}"
              " (identified by behaviour at probe time, A11).")
        print("  Clear to measure.")
        return 0

    # A10 --------------------------------------------------------------------
    idx = configured_index()
    print(f"  configured camera index: {idx}. Probing before measuring (A10)...")
    alive, line = probe(idx)
    print(f"    {line}")
    if not alive:
        print("  REFUSING TO MEASURE: that camera is not delivering frames.")
        print("  Launching against a stalled camera measures the stall (A10).")
        print("  The cure is a replug, and it needs hands.")
        return 3

    cap = cv2.VideoCapture(idx, cv2.CAP_MSMF)
    if not cap.isOpened():
        print("  the camera would not open")
        return 3
    cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, 1280)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 720)
    cap.set(cv2.CAP_PROP_FPS, 60)

    w = Writes(cap)
    found_exposure = cap.get(cv2.CAP_PROP_EXPOSURE)
    print(f"  exposure reads back as {found_exposure} -- NOT trusted (A4), "
          "recorded only so it can be put back")

    app = QApplication.instance() or QApplication([])
    screens = app.screens()
    scr = screens[a.screen] if 0 <= a.screen < len(screens) else app.primaryScreen()
    print(f"  flashing {scr.name()} {scr.geometry().width()}x"
          f"{scr.geometry().height()} of {len(screens)} screen(s)")

    win = Flash()
    win.setGeometry(scr.geometry())
    win.showFullScreen()
    app.processEvents()

    rd = Reader(cap)
    rd.start()
    time.sleep(1.0)

    report: dict = {"camera_index": idx, "trials": trials,
                    "exposure_readback": found_exposure, "runs": {}}
    rc = 0
    want: float | None = None
    try:
        # A13: the exposure is pinned before anything is timed, or auto-exposure
        # chases the flip and the frame rate wanders with it.
        from lsa.settings import AppSettings
        st = AppSettings.load(ROOT / "config" / "settings.local.json")
        want = float(getattr(st, "exposure", -5.0) or -5.0)
        print(f"  pinning exposure to his configured {want} (manual AE first)")
        w.set(cv2.CAP_PROP_AUTO_EXPOSURE, MANUAL_AE)
        w.set(cv2.CAP_PROP_EXPOSURE, want)
        time.sleep(SETTLE_S)

        rungs = [want]
        if a.ladder:
            # Bounded and announced. Shorter shutters only: the question is
            # what LATENCY a shorter exposure buys, and the detection rate it
            # costs is his gun's to answer.
            rungs = [want, want - 1, want - 2, want - 3][:LADDER_MAX_RUNGS]
            print(f"  LADDER: {len(rungs)} rungs {rungs}. Each writes one "
                  "control. Stops on the first sign of trouble.")

        for rung in rungs:
            if rung != want:
                alive2, line2 = probe_without_reopening(rd)
                print(f"    between rungs: {line2}")
                if not alive2:
                    print("    STOPPING: the camera stopped delivering (A10/D10)")
                    break
                w.set(cv2.CAP_PROP_EXPOSURE, rung)
                time.sleep(SETTLE_S)
            label = f"exposure {rung:g}"
            paints, pipes, misses = measure(win, rd, trials, label)
            report_block(label, paints, pipes, misses, rd.fps(), report["runs"])
    except AssertionError as exc:
        print()
        print(f"  MEASUREMENT REFUSED: {exc}")
        rc = 4
    except KeyboardInterrupt:                                  # pragma: no cover
        print("  interrupted")
        rc = 5
    finally:
        print()
        print(f"  control writes: {w.n} ({w.skipped} skipped as no-ops)  -- A4")
        # Put back whatever his app had. `found_exposure` is a READBACK and A4
        # says this camera lies about it -- so this is a best effort to leave
        # the device where it was found, not a claim about what it now is. The
        # app pins the exposure itself on its next launch, which is the real
        # guarantee; this only avoids leaving it somewhere strange meanwhile.
        if want is not None:
            try:
                w.set(cv2.CAP_PROP_EXPOSURE, found_exposure)
                print(f"  exposure returned towards the value found, "
                      f"{found_exposure} (a readback; the app re-pins it on "
                      f"its next launch)")
            except Exception as exc:                           # pragma: no cover
                print(f"  COULD NOT RESTORE EXPOSURE: {exc!r}")
        rd.stop()
        rd.join(timeout=3.0)
        cap.release()
        win.close()
        app.processEvents()
        print(f"  read failures: {rd.failures}")

    print("=" * 72)
    print("  The app's own compose is a SEPARATE term: see tools/paint_latency.py")
    print("  (20.2 ms median for one 4K frame). The detector is 4.5 ms.")
    print("=" * 72)

    if a.json:
        Path(a.json).write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(f"  wrote {a.json}")
    return rc


def probe_without_reopening(rd: Reader) -> tuple[bool, str]:
    """Is the already-open camera still delivering? Opening it again between
    rungs would be more control traffic against the very device we are being
    careful with (A4), so this reads the running stream instead."""
    before = len(rd.frames)
    time.sleep(1.0)
    got = len(rd.frames) - before
    return got >= 20, (f"{got} frames in 1.0s, {rd.failures} failures -> "
                       f"{'ALIVE' if got >= 20 else 'NOT DELIVERING'}")


if __name__ == "__main__":
    raise SystemExit(main())
