"""Environment tweaks that must be applied before OpenCV initialises.

Import this before cv2. `lsa/__init__.py` does, so `import lsa.anything` is
enough; modules that import cv2 at the top of the file do it explicitly.

OPENCV_VIDEOIO_MSMF_ENABLE_HW_TRANSFORMS=0
    Without it, opening a Logitech C910 through Media Foundation takes
    **73.8 seconds**, consistently, every time. With it, 0.43 seconds. Same
    camera, same format, same 30 fps once running -- the entire cost is MSMF
    negotiating hardware transforms during initialisation. Measured on this
    machine 2026-10-13; the C920 benefits too (0.31 s).

    Without this the only alternative was DirectShow, which on both cameras
    ignores the MJPG request, forces YUY2 and delivers 10 fps at 720p -- too
    slow for the multi-frame shot confirmation the detector depends on.
"""

from __future__ import annotations

import os
import sys

# PYTHON'S GIL SWITCH INTERVAL, and this is the largest single latency fix
# this app has had. MEASURED 2026-12-14 on a 2x Xeon E5-2683 v4, the real
# detector over real 1280x720 frames from his camera, against a thread doing
# the kind of pure-Python work a Qt paint path does:
#
#     switch interval   detector median   detector p95   paint throughput
#              5.00ms         1454.79ms      2176.74ms           6647/s
#              1.00ms         1154.41ms      1678.08ms           6516/s
#              0.20ms            7.48ms         9.72ms           5715/s
#     (no competing thread at all:  9.51ms)
#
# **194x on the detector for 14% of the drawing's throughput.** Fourteen per
# cent of a paint loop is imperceptible; a detector at 1454ms has already
# missed the 14ms budget by two orders of magnitude.
#
# WHY IT IS THIS BAD. `LaserDetector.process` crosses the Python/C boundary
# about ten times a frame -- split, max, subtract, blur, threshold, morph,
# connectedComponents. OpenCV releases the lock while it works, so each
# return has to RETAKE it, and the holder is only obliged to let go every
# switch interval. At 5ms, ten crossings behind a CPU-bound Python thread is
# fifty milliseconds of waiting in the best case, and far worse in practice
# because CPython's handoff is unfair: the thread that just released tends to
# win it straight back. That is the GIL convoy effect, and a capture loop
# against a paint loop is the exact shape it was described for.
#
# This project had already measured the same mechanism from the other end and
# written it in `introspect/view.py` -- "every millisecond it holds is a
# millisecond the detector may wait for... a slow endpoint is not merely
# slow" -- without connecting it to the capture loop's own cost.
#
# WHAT IT DOES NOT FIX: the lock is still one lock. Detection and drawing
# still take turns, they just take much shorter turns. The measured cure for
# the contention itself is to put the detector in its own PROCESS, where the
# same competing work costs it nothing at all (5.54ms against 456.08ms in the
# same thread). This is the cheap nine tenths of that, available today.
#
# Set here because it must apply to every thread the app will ever start, and
# this module is imported before anything else. 0.2ms, not lower: below about
# 0.1ms the handoffs themselves start to show up as overhead, and the gain
# above is already asymptotic by 0.2.
sys.setswitchinterval(0.0002)

os.environ.setdefault("OPENCV_VIDEOIO_MSMF_ENABLE_HW_TRANSFORMS", "0")

# Keep OpenCV's own thread pool modest: the capture thread is the only heavy
# consumer and the UI needs the rest of the machine to stay responsive.
os.environ.setdefault("OPENCV_VIDEOIO_PRIORITY_MSMF", "1000")

# QT TEXT MUST NOT BE SUB-PIXEL ANTIALIASED (measured 2026-10-17).
#
# Qt on Windows draws text through DirectWrite with ClearType, which writes
# COLOURED fringes on glyph edges. Pure grey text (red excess 0 by palette)
# measured red excess 49-86 on those edges when rendered through the native
# platform -- offscreen rendering has no sub-pixel text and showed 0, which is
# why every palette check passed while the camera read the text as laser hits
# whenever a layer appeared (the fake shots when 0 is pressed).
#
# The DirectWrite engine ignores QFont.NoSubpixelAntialias; the GDI engine
# honours it (and display/layers.mono() asks for it). The engine can only be
# chosen before QApplication exists, which is what this module is for. Never
# override a platform someone chose on purpose (tests set "offscreen").
if os.name == "nt":
    os.environ.setdefault("QT_QPA_PLATFORM", "windows:fontengine=gdi")


def opencv_threads() -> int:
    """Cap OpenCV's thread pool and return what it was set to.

    MEASURED 2026-12-14 on a 2x Xeon E5-2683 v4 (32 cores, 64 threads, two
    NUMA sockets), against seven real 1280x720 frames from a Kiyo Pro aimed
    at a 77" screen, 240 frames per cell after a 40-frame warmup:

        threads   full frame          cropped to the screen polygon
                  median    p95       median    p95
             1    18.14ms   28.42ms    3.70ms    4.94ms
             2    11.03ms   16.50ms    3.00ms    4.02ms
             4     6.85ms   12.87ms    2.67ms    3.84ms
             8     5.52ms   10.95ms    2.27ms    2.65ms   <- best cropped
            16     5.37ms    9.57ms    2.63ms    3.17ms   <- best full frame
            32     6.92ms   10.59ms    2.64ms    3.11ms
            64     9.81ms   14.61ms    3.97ms    4.77ms   <- OpenCV's DEFAULT

    OpenCV defaults to one worker per logical processor. On a 64-thread
    machine that is 64 workers dispatched for operations that take tens of
    microseconds on a 720p image, across two sockets, and then waited for.
    **At the default the p95 is 14.61ms, OVER the 14ms budget at which 60fps
    becomes 30** -- so the default alone was dropping frames off the cliff,
    while 16 threads does the identical work at a p95 of 9.57ms.

    One thread is the WORST of all at 18.14ms, so this is not a lack of
    parallelism: it is the cost of the dispatch. That also explains two
    things nothing else did -- detect_ms swinging 8-96ms inside one launch,
    and pinning the process to one socket making it erratically worse.

    8, because the detector now works on the cropped frame where 8 is the
    best cell, and `min` so this can only ever help: a machine with four
    cores keeps its four. Override with SCREENPLINK_CV_THREADS to measure.
    """
    import cv2  # imported lazily: this module must be importable BEFORE cv2

    want = os.environ.get("SCREENPLINK_CV_THREADS")
    try:
        n = int(want) if want else min(8, os.cpu_count() or 8)
    except ValueError:
        n = min(8, os.cpu_count() or 8)
    n = max(1, n)
    cv2.setNumThreads(n)
    return n
