"""What the APP itself costs between a shot being detected and the frame being composed.

    .venv\\Scripts\\python.exe tools\\paint_latency.py
    .venv\\Scripts\\python.exe tools\\paint_latency.py --frames 300
    .venv\\Scripts\\python.exe tools\\paint_latency.py --json out.json

WHY THIS EXISTS, 2026-12-15. His trigger-to-hole path on the TV PC is about
178 ms. The detector is 4.5 ms of it and the camera read is 8.7 ms; the rest has
never been decomposed, and my share of the estimate -- "the app is 15-20 ms of
it" -- was a guess. RULES C6 says measure the thing. This measures the app's own
half with NO camera, NO window and NO gun, so it costs him nothing and can run
in daylight.

WHAT IT MEASURES

  1. Composing one whole target frame in the SHOOTING state, at his 3840x2160
     and at 1920x1080, split two ways:
        settled    no new hole: the holes layer blits its baked pixmap
        new hole   the frame a shot lands on: the pixmap is re-baked
     That split is the point. `BulletHoles` bakes settled holes into a pixmap
     and blits it thereafter, so the expensive frame is the one he actually
     cares about -- the one where his hole appears.
  2. The same, layer by layer, so the costly layer is NAMED rather than
     guessed (C3: report the measurement, not just the verdict).
  3. `advance` and `paint` for EVERY registered mode, from `modes.available()`,
     so a drill added next year is covered without anyone remembering (E2).
  4. The shot hop: what `Mode.shot()` costs when a detection becomes a hit.

WHAT IT DOES NOT MEASURE, stated here so the number is not over-read. This
renders OFFSCREEN. It is the CPU cost of composing a frame. It does NOT include
the GPU present, the compositor, or the panel, which together are part of the
~160 ms still unaccounted for and need the real screen. Reporting this as
"the app's latency" would be C6 all over again, measuring the proxy.

SAFE BY CONSTRUCTION

  * `owned_files.isolate_outputs()` FIRST, before camera_lab is imported, so
    the log and the verdict images go somewhere that is not his (C11). A
    harness overwriting `recordings/verdict_screen.png` with simulated
    evidence is a recorded incident on this project.
  * The camera is made UNREACHABLE, not merely avoided: `auto_connect` is
    forced off for the construction only, and `capture_factory` is replaced
    with one that raises (A7: never open the camera from two processes).
  * Saving is disabled, so it cannot write his settings.
  * The lab-construction block is copied deliberately from
    `tests/test_ui_smoke.py` rather than reinvented. A second way to build a
    lab safely is a second definition free to drift (C7, E1).
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.append(str(ROOT / "tests"))

# The platform is chosen BEFORE Qt is imported, so argparse is too late and
# sys.argv has to be read by hand. Getting this wrong would be the worst kind
# of quiet failure: --onscreen would run against the offscreen platform and
# report "real screen" numbers that never touched the panel. The same family as
# B1's ClearType lesson -- offscreen and native are not the same renderer.
if "--onscreen" not in sys.argv:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
else:
    os.environ.pop("QT_QPA_PLATFORM", None)

from owned_files import isolate_outputs                              # noqa: E402

isolate_outputs("paint_latency")

from PySide6.QtCore import QRect                                     # noqa: E402
from PySide6.QtGui import QImage, QPainter                           # noqa: E402
from PySide6.QtWidgets import QApplication                           # noqa: E402

import lsa.modes as modes                                            # noqa: E402
from lsa.display.layers import BulletHoles                           # noqa: E402

HIS = (3840, 2160)
REF = (1920, 1080)

# Layers an operator turns on for development and that have no business being
# up while anyone is shooting. B1b: the camera pane alone lights 84% of the
# screen. Measuring with them visible would measure a state he never shoots in.
DEBUG_LAYERS = ("camera", "stats", "hits", "help", "verdict", "alert")


def ms(samples: list[float]) -> tuple[float, float]:
    """Median and p95 in milliseconds. Raises on an empty list: a measurement
    with no samples is C1 -- a step that quietly did nothing."""
    if not samples:
        raise AssertionError("no samples: this measurement did not run")
    s = sorted(samples)
    p95 = s[min(len(s) - 1, int(round(0.95 * (len(s) - 1))))]
    return statistics.median(s) * 1000.0, p95 * 1000.0


def build_lab():
    """A real CameraLab that cannot reach the camera and cannot write his files.

    Copied from tests/test_ui_smoke.py. See this module's docstring.
    """
    import lsa.settings as _settings
    _orig_load = _settings.AppSettings.load

    @staticmethod
    def _no_connect(path):
        st = _orig_load(path)
        st.auto_connect = False
        return st

    _settings.AppSettings.load = _no_connect
    try:
        from lsa.tools.camera_lab import CameraLab
        lab = CameraLab()
    finally:
        _settings.AppSettings.load = _orig_load

    assert lab.capture is None, "this tool must not open the camera"

    def _refuse(*_a, **_k):
        raise RuntimeError("paint_latency must never open a real camera")

    lab.capture_factory = _refuse
    lab.settings.auto_connect = True
    lab._save_settings = lambda *a, **k: None
    lab._schedule_save = lambda *a, **k: None
    return lab


def shooting_state(lab, drill: str = "ball"):
    """Hide what he never shoots with, PUT A DRILL UP, keep the holes.

    THE DRILL MATTERS AND THE FIRST VERSION LEFT IT OUT. Without this the scene
    sits in its launch state and the mode layer draws whatever that is, which is
    not a drill. The measurement was then labelled "shooting state" while
    showing no drill at all, and it put a whole-frame compose at 20-24 ms. On
    the real screen the same scene running Escalating Ball came in at 15.8 ms,
    and the gap was this, not the compositor.

    C2's shape: not the wrong process, but the wrong STATE of the right one.

    Returns (holes layer, mode host).
    """
    holes = None
    host = None
    for la in lab.scene.layers:
        if la.name in DEBUG_LAYERS:
            la.visible = False
        if isinstance(la, BulletHoles):
            holes = la
            la.visible = True
        if la.name == "modes":
            host = la
    if holes is None:
        raise AssertionError("no BulletHoles layer on the scene: nothing to time")
    if host is None:
        raise AssertionError("no mode host on the scene: cannot stage a drill")
    cls = next((c for c in modes.available() if c.name == drill), None)
    if cls is None:
        raise AssertionError(f"no drill named {drill!r} is registered")
    from PySide6.QtCore import QRect as _QR
    host.set_mode(cls(), lab.scene._context(time.perf_counter(), 1 / 60.0,
                                            _QR(0, 0, *HIS)), 1)
    return holes, host


def settle(holes, w: int, h: int, n: int = 17) -> None:
    """A full magazine of holes, BACKDATED past the impact flash.

    `Scene.advance` reads the real clock, so a tight loop leaves every hole
    inside `FLASH_S` and measures the flashing path for ever. Backdating is
    what `tests/test_ui_smoke.py` does for the same reason: it is the only way
    to render a settled hole without sleeping for it.
    """
    holes.clear()
    for i in range(n):
        holes.add(200.0 + (i * 137) % max(1, w - 400),
                  200.0 + (i * 211) % max(1, h - 400), index=i + 1, score=10)
    old = time.perf_counter() - 5.0
    for hole in holes.holes:
        hole.born = old


def time_scene(lab, holes, w: int, h: int, frames: int, condition: str,
               held: int = 17):
    """Compose whole target frames in one of the three conditions that really
    occur. Getting this split right is the whole measurement.

    `_paint_all` bakes SETTLED holes into a pixmap and blits it, drawing live
    only those still inside FLASH_S. So after one shot:

      settled   nothing new: blit, and the cost does not grow with his score
      flashing  the 0.22 s after a hit: blit + that one hole drawn live
      rebake    the single frame where the new hole becomes settled and the
                pixmap is rebuilt with every hole in it

    A first version of this tool added a hole on EVERY frame, which re-baked
    every frame and piled up to the 80-hole cap, and reported 57 ms. That is
    not a condition his bench can be in. C6: measure the thing.
    """
    rect = QRect(0, 0, w, h)
    img = QImage(w, h, QImage.Format_RGB32)
    out: list[float] = []

    def compose() -> float:
        lab.scene.advance(rect)
        p = QPainter(img)
        t0 = time.perf_counter()
        lab.scene.paint(p, rect)
        dt = time.perf_counter() - t0
        p.end()
        return dt

    if condition == "settled":
        settle(holes, w, h, held)
        compose()                                  # pay the first bake once
        for _ in range(frames):
            out.append(compose())

    elif condition == "flashing":
        settle(holes, w, h, held)
        compose()
        holes.add(w * 0.5, h * 0.5, index=held + 1, score=10)   # born = now
        for _ in range(frames):
            # Keep it inside the flash window however long the loop takes.
            holes.holes[-1].born = time.perf_counter() - 0.01
            out.append(compose())

    elif condition == "rebake":
        # One sample per rebuild: the key changes only when the settled set
        # does, so the pixmap has to be invalidated again for each sample.
        for i in range(frames):
            settle(holes, w, h, held)
            compose()
            holes.add(w * 0.5, h * 0.5, index=held + 1, score=10)
            holes.holes[-1].born = time.perf_counter() - BulletHoles.FLASH_S - 0.01
            out.append(compose())
    else:                                           # pragma: no cover
        raise AssertionError(f"unknown condition {condition!r}")
    return out


def time_layers(lab, holes, w: int, h: int, frames: int):
    """Per-layer compose cost, with a fresh hole every frame."""
    rect = QRect(0, 0, w, h)
    img = QImage(w, h, QImage.Format_RGB32)
    per: dict[str, list[float]] = {}
    settle(holes, w, h)
    holes.add(w * 0.5, h * 0.5, index=18, score=10)
    for i in range(frames):
        holes.holes[-1].born = time.perf_counter() - 0.01   # stay in the flash
        lab.scene.advance(rect)
        ctx = lab.scene._context(time.perf_counter(), 1 / 60.0, rect)
        for la in lab.scene.layers:
            if not la.visible:
                continue
            p = QPainter(img)
            t0 = time.perf_counter()
            try:
                la.paint(p, ctx)
            except Exception as exc:                       # pragma: no cover
                p.end()
                per.setdefault(la.name + " RAISED", []).append(0.0)
                print(f"    {la.name}: raised {exc!r}")
                continue
            per.setdefault(la.name, []).append(time.perf_counter() - t0)
            p.end()
    return per


def time_modes(w: int, h: int, frames: int):
    """advance / paint / shot for every registered mode."""
    from figure_helpers import context
    rect = QRect(0, 0, w, h)
    img = QImage(w, h, QImage.Format_RGB32)
    rows = []
    for cls in modes.available():
        m = cls()
        if hasattr(m, "_rng"):
            m._rng.seed(5)
        t = 100.0
        m.start(context(now=t))
        adv: list[float] = []
        pnt: list[float] = []
        sht: list[float] = []
        for i in range(frames):
            t += 1 / 60.0
            ctx = context(now=t)
            t0 = time.perf_counter()
            m.advance(ctx)
            adv.append(time.perf_counter() - t0)
            p = QPainter(img)
            t0 = time.perf_counter()
            m.paint(p, ctx)
            pnt.append(time.perf_counter() - t0)
            p.end()
            if i % 20 == 19:
                pt = m.aim_point(ctx) if hasattr(m, "aim_point") else None
                if pt:
                    t0 = time.perf_counter()
                    m.shot(modes.ShotEvent(pt[0], pt[1], t, i), ctx)
                    sht.append(time.perf_counter() - t0)
        rows.append((cls.name, adv, pnt, sht))
    return rows


def measure_onscreen(lab, seconds: float, report: dict) -> None:
    """The REAL window, fullscreen on his panel, so the present and the
    compositor are inside the number.

    Offscreen measures the CPU cost of composing a frame. What it cannot see is
    everything after `paintEvent` returns: Qt flushing the backing store, the
    driver, and the desktop compositor. The ACHIEVED frame interval does
    include all of it, so interval minus compose is what the present costs.

    He gave the screen for this explicitly. It is bounded, it announces how
    long it will take, it closes on Escape, and it gives the screen back
    (RULES S, D3, D10).
    """
    from lsa.display.window import TargetWindow

    app = QApplication.instance()
    # Assert the EFFECT, not the attempt (C1). If this is still the offscreen
    # platform then nothing below touches his panel and every number would be a
    # second copy of the offscreen run wearing a different label.
    plat = app.platformName()
    if plat == "offscreen":
        raise AssertionError(
            "the Qt platform is still 'offscreen': this would report screen "
            "numbers that never reached the screen")
    print(f"   Qt platform: {plat}")
    scr = app.primaryScreen()
    geo = scr.geometry()
    print(f"   screen: {scr.name()} {geo.width()}x{geo.height()}"
          f"  devicePixelRatio {scr.devicePixelRatio()}")

    win = TargetWindow(lab.scene, target_fps=60)
    stamps: list[float] = []
    win.painted.connect(lambda: stamps.append(time.perf_counter()))
    win.setGeometry(geo)
    win.showFullScreen()
    app.processEvents()
    time.sleep(0.5)

    host = None
    for la in lab.scene.layers:
        if la.name == "modes":
            host = la
            break

    def run(label: str, setup=None, per_frame=None) -> None:
        rect = win.rect()
        ctx = lab.scene._context(time.perf_counter(), 1 / 60.0, rect)
        if setup is not None:
            setup(ctx)
        stamps.clear()
        end = time.perf_counter() + seconds
        last_extra = 0.0
        while time.perf_counter() < end:
            app.processEvents()
            if per_frame is not None and time.perf_counter() - last_extra > 0.5:
                per_frame()
                last_extra = time.perf_counter()
            time.sleep(0.001)
        if len(stamps) < 5:
            print(f"   {label:<26}only {len(stamps)} repaints in {seconds:.0f}s"
                  "  <- the screen was static, nothing to time")
            report[label] = {"frames": len(stamps), "static": True}
            return
        iv = [stamps[i] - stamps[i - 1] for i in range(1, len(stamps))]
        med, p95 = ms(iv)
        fps = 1000.0 / med if med > 0 else 0.0
        print(f"   {label:<26}{med:>8.2f}ms{p95:>9.2f}ms{fps:>9.1f} fps"
              f"{len(stamps):>8} frames")
        report[label] = {"interval_median_ms": med, "interval_p95_ms": p95,
                         "achieved_fps": fps, "frames": len(stamps)}

    holes = None
    for la in lab.scene.layers:
        if isinstance(la, BulletHoles):
            holes = la

    print(f"   {'condition':<26}{'interval':>8}{'p95':>9}{'achieved':>9}"
          f"{'painted':>8}")
    try:
        run("menu (as launched)")

        for name in ("static", "ball", "balls"):
            cls = next((c for c in modes.available() if c.name == name), None)
            if cls is None or host is None:
                continue

            def setup(ctx, cls=cls):
                host.set_mode(cls(), ctx, 1)
                if holes is not None:
                    holes.clear()
            run(f"drill: {name}", setup=setup)

        if holes is not None and host is not None:
            cls = next((c for c in modes.available() if c.name == "ball"), None)
            if cls is not None:
                def setup17(ctx, cls=cls):
                    host.set_mode(cls(), ctx, 1)
                    settle(holes, geo.width(), geo.height(), 17)
                run("drill: ball + 17 holes", setup=setup17)

                def setup_live(ctx, cls=cls):
                    host.set_mode(cls(), ctx, 1)
                    settle(holes, geo.width(), geo.height(), 17)

                def land():
                    holes.add(geo.width() * 0.5, geo.height() * 0.5,
                              index=99, score=10)
                run("drill: ball + a hole lands", setup=setup_live,
                    per_frame=land)
    finally:
        win.painted.disconnect()
        win.close()
        app.processEvents()
        print("   screen released.")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--frames", type=int, default=180)
    ap.add_argument("--onscreen", action="store_true",
                    help="ALSO measure on the real screen. TAKES THE SCREEN.")
    ap.add_argument("--seconds", type=float, default=6.0,
                    help="seconds per on-screen condition")
    ap.add_argument("--json", default="")
    a = ap.parse_args()
    frames = max(30, a.frames)

    print("=" * 72)
    print("APP-SIDE COMPOSE COST -- offscreen, no camera, no window, no gun")
    print("=" * 72)
    print(f"  frames per condition: {frames}")
    print("  OFFSCREEN: this is the CPU cost of composing a frame. It does NOT")
    print("  include the GPU present, the compositor or the panel.")
    print()

    app = QApplication.instance() or QApplication([])
    print("  building the lab (camera unreachable, saving disabled) ...")
    lab = build_lab()
    holes, host = shooting_state(lab, drill="ball")
    print(f"  layers: {[la.name for la in lab.scene.layers if la.visible]}")
    print("  drill up: ball (Escalating Ball). The mode layer is half the")
    print("  frame, so a measurement with no drill up measures nothing real.")
    print()

    report: dict = {"frames": frames, "scene": {}, "layers": {}, "modes": {}}

    print("1. ONE WHOLE TARGET FRAME, shooting state, 17 holes held")
    print(f"   {'resolution':<14}{'condition':<12}{'median':>10}{'p95':>10}")
    for (w, h) in (HIS, REF):
        for label in ("settled", "flashing", "rebake"):
            sm = time_scene(lab, holes, w, h, frames, label)
            med, p95 = ms(sm)
            print(f"   {f'{w}x{h}':<14}{label:<12}{med:>9.2f}ms{p95:>9.2f}ms")
            report["scene"][f"{w}x{h}/{label}"] = {"median_ms": med, "p95_ms": p95}
    print()

    print(f"1b. DOES THE REBAKE GROW WITH HIS SCORE? at {HIS[0]}x{HIS[1]}")
    print(f"   {'holes held':<14}{'rebake median':>16}{'p95':>10}")
    for held in (1, 17, 40, BulletHoles.MAX_HOLES):
        sm = time_scene(lab, holes, HIS[0], HIS[1], max(20, frames // 4),
                        "rebake", held=held)
        med, p95 = ms(sm)
        print(f"   {held:<14}{med:>15.2f}ms{p95:>9.2f}ms")
        report["rebake_vs_holes"] = report.get("rebake_vs_holes", {})
        report["rebake_vs_holes"][str(held)] = {"median_ms": med, "p95_ms": p95}
    print()

    print(f"2. LAYER BY LAYER at {HIS[0]}x{HIS[1]}, 17 settled holes + one flashing")
    per = time_layers(lab, holes, HIS[0], HIS[1], frames)
    rows = sorted(((n, *ms(v)) for n, v in per.items()),
                  key=lambda r: r[1], reverse=True)
    print(f"   {'layer':<22}{'median':>10}{'p95':>10}")
    for n, med, p95 in rows:
        print(f"   {n:<22}{med:>9.3f}ms{p95:>9.3f}ms")
        report["layers"][n] = {"median_ms": med, "p95_ms": p95}
    print()

    print(f"3. EVERY REGISTERED MODE at {HIS[0]}x{HIS[1]}")
    print(f"   {'mode':<14}{'advance':>11}{'paint':>11}{'shot':>11}")
    for name, adv, pnt, sht in time_modes(HIS[0], HIS[1], frames):
        a_med = ms(adv)[0]
        p_med = ms(pnt)[0]
        s_med = ms(sht)[0] if sht else float("nan")
        s_txt = f"{s_med:>10.3f}ms" if sht else f"{'no aim pt':>11}"
        print(f"   {name:<14}{a_med:>10.3f}ms{p_med:>10.3f}ms{s_txt}")
        report["modes"][name] = {"advance_ms": a_med, "paint_ms": p_med,
                                 "shot_ms": (s_med if sht else None)}
    print()

    if a.onscreen:
        conditions = 6
        print(f"4. ON THE REAL SCREEN. This TAKES THE SCREEN for about "
              f"{conditions * a.seconds + 6:.0f}s. Escape closes it.")
        report["onscreen"] = {}
        measure_onscreen(lab, a.seconds, report["onscreen"])
        print()
        off = report["scene"].get(f"{HIS[0]}x{HIS[1]}/settled", {})
        base = off.get("median_ms")
        got = report["onscreen"].get("drill: ball", {}).get("interval_median_ms")
        if base and got:
            print(f"   offscreen compose of one 4K frame   {base:.2f} ms")
            print(f"   achieved interval, same screen      {got:.2f} ms")
            print(f"   difference (present + compositor")
            print(f"              + the drill's own paint) {got - base:+.2f} ms")
            print("   The drill's paint is in that gap too, so this bounds the")
            print("   present from above rather than isolating it.")
        print()

    worst = max(v["p95_ms"] for v in report["scene"].values())
    print("=" * 72)
    print(f"  worst whole-frame compose, p95, any condition: {worst:.2f} ms")
    print("  Read it against the 16.7 ms of one frame at 60 fps, and against")
    print("  the ~178 ms trigger-to-hole path this is one term of.")
    print("=" * 72)

    if a.json:
        Path(a.json).write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(f"  wrote {a.json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
