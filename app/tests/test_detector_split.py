"""The detector in its own process: the same answers, or it does not ship.

No camera, no screen, no sound. It DOES start a real child process, because
the whole point of the change is a process boundary and a stand-in for the
boundary would test the stand-in.

WHY THIS SUITE IS SHAPED AROUND `main()`. `multiprocessing` on Windows has
only the spawn start method, and spawn re-imports the parent's main module
in the child. Without the guard at the bottom, every check in here would run
again inside every worker this suite starts, recursively. That is not a
theoretical tidiness point: it is the same fault that would have made the
frozen build launch a second whole app, which is why
`packaging/screenplink_entry.py` now calls `freeze_support()`.

Each section names what turns it red when reverted.
"""

from __future__ import annotations

import safe_stdio  # noqa: F401  -- a suite's own printer must not crash it

import os
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "src"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import cv2                                               # noqa: E402
import numpy as np                                       # noqa: E402

from lsa.detect import wire                              # noqa: E402
from lsa.detect.laser import (Detection, DetectorParams,  # noqa: E402
                              LaserDetector, ScoreMode, roi_mask, score_image)
from lsa.detect import worker as W                       # noqa: E402
from lsa.detect.remote import RemoteDetector             # noqa: E402
from lsa.detect.wire import FrameResult                  # noqa: E402
from lsa.introspect import readonly                      # noqa: E402

CHECKS = 0
FAILED: list = []

# A SUITE THAT SPAWNS PROCESSES CAN HANG, AND A HANG STOPS run_tests.bat
# WITHOUT SAYING WHY. The one fault that would do it is a large payload sent
# over the control pipe: that send blocks until the worker reads, and the
# worker is asleep on a semaphore the sender has not posted yet. The gain-map
# check below exists precisely to exercise that path, so it needs a floor
# under it.
def _watchdog(seconds: float = 300.0):
    import threading

    def _bite():
        print(f"\nTIMED OUT after {seconds:g}s. Something in this suite is "
              f"blocked -- the likeliest cause by far is a large payload sent "
              f"over the detector worker's control pipe instead of through "
              f"shared memory. See lsa/detect/worker.py's docstring.")
        sys.stdout.flush()
        os._exit(1)

    t = threading.Timer(seconds, _bite)
    t.daemon = True
    t.start()
    return t


def check(ok, what, detail=""):
    global CHECKS
    CHECKS += 1
    print(f"  [{'PASS' if ok else 'FAIL'}] {what}" + (f" -- {detail}" if detail else ""))
    if not ok:
        FAILED.append(what)


# The production gate, not the suite's loose one: `min_area` is 43 because a
# phantom shot could score under the 2 px that used to be there.
PARAMS = DetectorParams(
    mode=ScoreMode.CHROMA, threshold=40, min_peak=50, blur=3,
    min_area=43, use_background=True, bg_alpha=0.05,
    max_blobs=4, min_separation=10.0,
)


def wire_ring() -> int:
    """The proxy's ring size, read from the code rather than repeated here."""
    from lsa.detect.remote import RING
    return int(RING)


def make_frame(dots) -> np.ndarray:
    """The same shape of frame `test_detector` uses: ghost, decoy, dots."""
    f = np.full((480, 640, 3), 28, np.uint8)
    f[200:260, 100:200] = (40, 40, 95)
    cv2.putText(f, "TARGET", (380, 120), cv2.FONT_HERSHEY_SIMPLEX, 1.0,
                (70, 70, 70), 2)
    for cx, cy in dots:
        cv2.circle(f, (cx, cy), 5, (110, 120, 255), -1)
        cv2.circle(f, (cx, cy), 2, (255, 255, 255), -1)
    return f


#: A scripted session: quiet frames, single hits, a two-gun frame, and a
#: rejection (a dot just outside the ROI set below).
#:
#: THE LAST FOUR FRAMES ARE DELIBERATELY ALL DIFFERENT, and a check below
#: enforces it. The first version of this script ended with four identical
#: empty frames, which made the snapshot checks UNFALSIFIABLE: pointing the
#: worker at the wrong ring slot still returned a byte-identical picture, so
#: a fault injected to prove the check works passed instead. That is the same
#: mistake as the two fault injections of 2026-12-15 that proved nothing --
#: a check is not verified until the RIGHT fault turns it red, and a check
#: that cannot go red is decoration.
SCRIPT = [
    [], [], [],
    [(320, 240)], [(320, 240)], [(320, 240)],
    [], [],
    [(120, 300)], [(120, 300)],
    [], [],
    [(200, 150), (460, 330)], [(200, 150), (460, 330)],
    [], [],
    [(600, 450)],                        # outside the polygon below
    # The ring's worth of distinct frames the snapshot checks need:
    [(150, 120)], [(250, 220)], [(350, 320)], [(450, 140)],
]


def main() -> int:
    _watchdog()
    # =====================================================================
    print("\n=== 1. the wire: one frame's result, there and back ===")
    # RED WHEN REVERTED: pack or unpack dropping, reordering or rounding any
    # field. The fields are enumerated from `FrameResult` itself, so a field
    # added later is covered by this check without it being edited.
    full = FrameResult(
        frame_index=1234567,
        process_ms=8.7651234,
        candidates=3,
        frame_peak=211,
        dim_peak=37,
        off_screen_peak=19,
        rejected_roi=4,
        dim_pos=(123.25, 456.75),
        amp_gate=(41.5, 64.0, 3.25, 11.5, 22.75),
        halo=(188, 77.125, 99.375),
        big_rejected=(201, 11.5, 22.25, 1750.5),
        rejects={"area": 1, "shape": 2, "dim": 3, "roi": 4,
                 "amp_area": 5, "halo": 6},
        detections=[
            Detection(x=1.5, y=2.25, area=78.5, peak=200, frame_index=1234567,
                      timestamp=98765.4321, nx=0.25, ny=0.5, width=11.0,
                      height=9.5, elongation=1.1578947368421053),
            Detection(x=600.125, y=400.875, area=52.0, peak=61,
                      frame_index=1234567, timestamp=98765.4321, nx=0.9377,
                      ny=0.8351, width=8.0, height=7.0, elongation=1.1428),
        ],
        rejected_blobs=[
            ("big", 1.5, 2.5, 99, 2000.0, 60.0, 55.0, 1.0909),
            ("amp_area", 3.5, 4.5, 21, 30.0, 6.0, 5.0, 1.2),
            ("shape", 5.5, 6.5, 70, 120.0, 40.0, 4.0, 10.0),
            ("dim", 7.5, 8.5, 31, 90.0, 10.0, 9.0, 1.1111),
            ("roi", 9.5, 10.5, 150, 300.0, 20.0, 18.0, 1.1111),
            ("halo", 11.5, 12.5, 180, 250.0, 19.0, 17.0, 1.1176),
        ],
    )
    buf = bytearray(wire.RESULT_BYTES)
    used = wire.pack_into(buf, full)
    back = wire.unpack_from(buf)

    names = FrameResult.field_names()
    check(len(names) == 14 and "detections" in names and "rejects" in names,
          f"FrameResult publishes its own field list ({len(names)} fields), so "
          f"this suite enumerates them instead of repeating them",
          ", ".join(names))

    bad = []
    for nm in names:
        a, b = getattr(full, nm), getattr(back, nm)
        if nm == "detections":
            same = (len(a) == len(b)
                    and all(vars(x) == vars(y) for x, y in zip(a, b)))
        else:
            same = a == b
        if not same:
            bad.append(f"{nm}: {a!r} != {b!r}")
    check(not bad, "every field survives the round trip exactly, detections "
                   "and reject rows included", "; ".join(bad))

    check(isinstance(back.detections[0].peak, int)
          and isinstance(back.detections[0].frame_index, int)
          and isinstance(back.rejected_blobs[0][3], int),
          "peaks and frame indices come back as INTEGERS, so rejected.csv and "
          "the recorder's CSV still read as evidence",
          f"{type(back.detections[0].peak).__name__}, "
          f"{type(back.rejected_blobs[0][3]).__name__}")

    empty = FrameResult(frame_index=9)
    wire.pack_into(buf, empty)
    e = wire.unpack_from(buf)
    check(e.dim_pos is None and e.amp_gate is None and e.halo is None
          and e.big_rejected is None and e.detections == []
          and e.rejected_blobs == [] and e.frame_index == 9,
          "an empty frame comes back EMPTY: the four optional tuples are None "
          "and not a tuple of zeros, which a reader would treat as a near miss "
          "at the origin",
          f"{e.dim_pos}, {e.amp_gate}, {e.halo}, {e.big_rejected}")

    check(e.rejects == {"area": 0, "shape": 0, "dim": 0, "roi": 0,
                        "amp_area": 0, "halo": 0},
          "the rejects dict comes back with exactly the six keys `_blobs` "
          "builds, so `.get()` is never answering 0 for a live counter",
          repr(e.rejects))

    check(used <= wire.RESULT_BYTES,
          f"a full result fits the buffer both sides size from RESULT_BYTES "
          f"({used} of {wire.RESULT_BYTES})")

    raised = None
    try:
        wire.pack_into(buf, FrameResult(rejected_blobs=[("invented", 0, 0, 0, 0, 0, 0, 0)]))
    except ValueError as exc:
        raised = exc
    check(raised is not None and "REJECT_REASONS" in str(raised),
          "a reject reason the wire does not know RAISES instead of packing as "
          "code 0, because a reason reported under the wrong name is a "
          "diagnostic that lies", repr(raised))

    raised = None
    try:
        wire.pack_into(buf, FrameResult(
            detections=[Detection(x=0, y=0, area=0, peak=0, frame_index=0,
                                  timestamp=0)] * (wire.MAX_DETECTIONS + 1)))
    except ValueError as exc:
        raised = exc
    check(raised is not None and "never correct to drop one" in str(raised),
          "more detections than the wire can carry RAISES instead of "
          "truncating: a detector silently reporting three of four hits is "
          "the worst thing this project could ship", repr(raised))

    # =====================================================================
    print("\n=== 2. the pure helpers are the SAME code the hot path runs ===")
    # RED WHEN REVERTED: a copy of either function drifting from the
    # detector's. This is the fault that let `Probe.bar()` come apart from
    # `_on_noise_measured` -- two definitions of one number.
    frame = make_frame([(320, 240), (120, 300)])
    for mode in (ScoreMode.CHROMA, ScoreMode.RED, ScoreMode.GRAY):
        d = LaserDetector(DetectorParams(mode=mode))
        check(np.array_equal(d._score(frame), score_image(frame, mode)),
              f"score_image is byte-identical to the detector's own _score in "
              f"{mode.value} mode")

    poly = ((40.0, 40.0), (600.0, 60.0), (590.0, 420.0), (50.0, 400.0))
    for margin in (0.0, 7.0):
        d = LaserDetector(DetectorParams(roi_polygon=poly, roi_margin=margin))
        mine = d._roi_image((480, 640))
        pure = roi_mask((480, 640), poly, margin, 1.0)
        check(mine is not None and np.array_equal(mine, pure),
              f"roi_mask is byte-identical to the detector's own _roi_image at "
              f"margin {margin:g}, erosion included")

    d = LaserDetector(DetectorParams(roi_polygon=poly, roi_margin=0.0))
    first = d._roi_image((480, 640))
    check(d._roi_image((480, 640)) is first,
          "the detector still CACHES its ROI mask rather than rebuilding it "
          "per frame; extracting the builder did not remove the cache")

    # =====================================================================
    print("\n=== 3. the proxy answers everything the app reads, derived ===")
    # RED WHEN REVERTED: adding a read to the capture loop, or to the
    # instrument's allowlist, without giving the proxy anything to answer
    # with. The names are SCRAPED FROM THE SOURCE, not typed here, because a
    # list typed here is the thing that goes stale -- which is exactly how
    # `status.py` came to look for his calibration in the wrong folder.
    src = (HERE.parent / "src" / "lsa" / "camera" / "capture.py").read_text(
        encoding="utf-8")
    read_names = set(re.findall(r"self\._detector\.(\w+)", src))
    read_names |= set(re.findall(r"(?<![\w.])det\.(\w+)", src))
    # `det` MEANS TWO THINGS IN capture.py, which this check found rather
    # than assumed: the capture loop aliases the detector to `det`, and
    # `_build_preview` loops `for det in dets` over Detections. So anything
    # that is a field of `Detection` is not a read of the detector. Derived
    # from the dataclass, not listed, for the same reason the names above are
    # scraped from the source.
    read_names -= set(Detection.__dataclass_fields__)
    read_names.discard("close")        # guarded with getattr, by design
    read_names.discard("attach_log")   # ditto
    check(len(read_names) >= 15,
          f"the capture loop's reads were found in the source, not assumed "
          f"({len(read_names)} names)", ", ".join(sorted(read_names)))

    proxy = RemoteDetector(PARAMS)
    missing = []
    for nm in sorted(read_names):
        try:
            getattr(proxy, nm)
        except Exception as exc:                          # noqa: BLE001
            missing.append(f"{nm} ({exc!r})")
    check(not missing,
          "every name the capture loop reads off the detector is answerable on "
          "the proxy with no worker running", "; ".join(missing))

    missing = []
    for nm in sorted(readonly.DETECTOR_READ):
        try:
            getattr(proxy, nm)
        except Exception as exc:                          # noqa: BLE001
            missing.append(f"{nm} ({exc!r})")
    check(not missing,
          "every name on the instrument's DETECTOR_READ allowlist is "
          "answerable on the proxy, so no endpoint answers with a silent "
          "AttributeError", "; ".join(missing))

    real = LaserDetector(PARAMS)
    drift = []
    for nm, val in vars(real).items():
        if not nm.startswith("last_"):
            continue
        if not hasattr(proxy, nm):
            drift.append(f"{nm} absent")
            continue
        mine = getattr(proxy, nm)
        if nm in ("last_score", "last_mask"):
            continue            # the worker's arrays; None without one
        if type(mine) is not type(val):
            drift.append(f"{nm}: {type(mine).__name__} vs {type(val).__name__}")
    check(not drift,
          "every `last_*` the real detector starts with exists on the proxy "
          "with the same starting type, so a reader cannot tell them apart "
          "before the first frame", "; ".join(drift))

    check("snapshot" in readonly.DETECTOR_READ,
          "`snapshot` is on the instrument's allowlist, because /score now "
          "asks the detector for one consistent read instead of taking four")

    # =====================================================================
    print("\n=== 4. a real worker, over a real session, answers identically ===")
    # THE PROOF, and the one this whole change stands on. Same frames, same
    # order, same params, from a fresh state on both sides. RED WHEN
    # REVERTED: any difference at all in what is detected or reported.
    params = DetectorParams(**vars(PARAMS))
    params.roi_polygon = poly
    params.roi_margin = 2.0

    local = LaserDetector(params)
    rem = RemoteDetector(params)
    said: list = []
    rem.attach_log(said.append)

    frames = [make_frame(dots) for dots in SCRIPT]
    # THE CHECK THAT GUARDS THE CHECKS BELOW. See SCRIPT's own comment: with
    # identical frames in neighbouring ring slots, every snapshot check here
    # passes whether the worker reads the right slot or not.
    from itertools import combinations
    tail = frames[-wire_ring():]
    check(all(not np.array_equal(a, b) for a, b in combinations(tail, 2)),
          f"the last {len(tail)} frames (one ring's worth) are all different "
          f"pictures, so a snapshot that read the wrong slot CANNOT return a "
          f"byte-identical answer and pass by luck")
    local_out, rem_out = [], []
    local_state, rem_state = [], []
    SCALARS = ("last_candidates", "last_frame_peak", "last_dim_peak",
               "last_dim_pos", "last_off_screen_peak", "last_rejected_roi",
               "last_rejects", "last_halo", "last_amp_gate",
               "last_big_rejected")
    for i, f in enumerate(frames):
        t = i * (1.0 / 60.0)
        local_out.append(local.process(f, timestamp=t))
        rem_out.append(rem.process(f, timestamp=t))
        local_state.append({k: getattr(local, k) for k in SCALARS})
        rem_state.append({k: getattr(rem, k) for k in SCALARS})

    check(rem._local is None,
          "the worker carried the whole session without falling back to "
          "in-process detection",
          "; ".join(said[-3:]) if rem._local is not None else "")

    check(bool(rem.worker_info) and rem.worker_info.get("pid")
          and rem.worker_info["pid"] != os.getpid(),
          "the detection really did happen in ANOTHER process",
          f"worker pid {rem.worker_info.get('pid')} vs this one {os.getpid()}")

    check(float(rem.worker_info.get("switch_interval_s", 1.0)) <= 0.001,
          "the worker's own switch interval is lsa._env's and not Python's "
          "default, CHECKED rather than assumed -- Windows has no fork, so "
          "_env had to run again in the child",
          f"{float(rem.worker_info.get('switch_interval_s', -1)) * 1000:.2f} ms")

    diffs = []
    for i, (a, b) in enumerate(zip(local_out, rem_out)):
        if len(a) != len(b):
            diffs.append(f"frame {i}: {len(a)} detections vs {len(b)}")
            continue
        for j, (x, y) in enumerate(zip(a, b)):
            if vars(x) != vars(y):
                diffs.append(f"frame {i} det {j}: {vars(x)} != {vars(y)}")
    check(not diffs,
          f"every detection in all {len(frames)} frames is identical, field "
          f"for field, across the process boundary",
          "; ".join(diffs[:4]))

    n_found = sum(1 for o in local_out if o)
    check(n_found >= 6,
          f"the session actually detected something, so the comparison above "
          f"is not two empty lists agreeing ({n_found} frames with detections)")

    diffs = []
    for i, (a, b) in enumerate(zip(local_state, rem_state)):
        for k in SCALARS:
            if a[k] != b[k]:
                diffs.append(f"frame {i} {k}: {a[k]!r} != {b[k]!r}")
    check(not diffs,
          "every near-miss field the capture loop reports is identical too: "
          "the peaks, the rejects dict, the halo, the size gate and the "
          "off-screen count", "; ".join(diffs[:4]))

    rejected = sum(sum(s["last_rejects"].values()) for s in local_state)
    check(rejected > 0,
          f"the session also REJECTED things, so the rejection fields above "
          f"were carrying real values ({rejected} rejections)")

    check(rem.last_process_ms > 0.0,
          "the worker reports its own detection time, which is the number the "
          "stats line and the instrument read",
          f"{rem.last_process_ms:.2f} ms")

    check(rem._frame_index == local._frame_index == len(frames) - 1,
          "the frame index tracks exactly, so /score and the preview cannot "
          "straddle two passes without saying so",
          f"{rem._frame_index} vs {local._frame_index}")

    # ---- the arrays, which is where the reverted crop went wrong ----------
    snap_r = rem.snapshot(None)
    snap_l = local.snapshot(frames[-1])
    check(snap_r is not None and snap_l is not None,
          "both detectors answer a snapshot after a session")
    if snap_r and snap_l:
        fr_r, sc_r, bg_r, rc_r = snap_r.frame, snap_r.score, snap_r.bg, snap_r.recip
        fr_l, sc_l, bg_l, rc_l = snap_l.frame, snap_l.score, snap_l.bg, snap_l.recip
        idx_r, ok_r = snap_r.frame_index, snap_r.consistent
        idx_l, ok_l = snap_l.frame_index, snap_l.consistent
        check(snap_r.candidates == snap_l.candidates,
              "the snapshot CARRIES its own frame's detection count, so /score "
              "inverts the background update with the rate that frame actually "
              "used instead of reading the count from outside the consistent "
              "set", f"{snap_r.candidates} vs {snap_l.candidates}")
        check(np.array_equal(sc_r, sc_l),
              "the final score image is byte-identical across the boundary, "
              "so /score's arithmetic reports the same thing either way",
              f"shapes {sc_r.shape} vs {sc_l.shape}")
        check(bg_r is not None and bg_l is not None
              and bg_r.shape == bg_l.shape
              and float(np.abs(bg_r - bg_l).max()) == 0.0,
              "THE BACKGROUND MODEL comes back at FRAME SIZE and identical. "
              "This is the exact check the reverted score-chain crop would "
              "have failed: there the model became crop-sized while the "
              "instrument resized it to the frame, stretching it over the "
              "whole image with every other check green",
              f"{None if bg_r is None else bg_r.shape} vs "
              f"{None if bg_l is None else bg_l.shape}")
        check(np.array_equal(fr_r, frames[-1]),
              "the snapshot's FRAME is the frame that produced its score, not "
              "the next one the ring already holds",
              f"{fr_r.shape}")
        check(idx_r == idx_l == len(frames) - 1 and ok_r and ok_l,
              "both report the frame index the snapshot belongs to, and both "
              "report it as consistent", f"{idx_r} / {idx_l}")

    mask_r, mask_l = rem.last_mask, local.last_mask
    check(mask_r is not None and mask_l is not None
          and np.array_equal(mask_r, mask_l),
          "`last_mask` is identical and at FRAME size, which the camera pane "
          "and the instrument both draw in frame coordinates",
          f"{None if mask_r is None else mask_r.shape} vs "
          f"{None if mask_l is None else mask_l.shape}")

    # ---- one fetch per frame, not one per attribute ----------------------
    before = rem._snap_cache_index
    _a, _b, _c = rem.last_score, rem._bg, rem._recip
    check(rem._snap_cache_index == rem._frame_index and before == rem._frame_index,
          "three array reads inside one frame are ONE fetch, and they are "
          "therefore from one pass -- the failure mode being avoided is four "
          "fetches from four frames with an index check that passes anyway")

    # ---- control commands reach the other process ------------------------
    rem.reset_background()
    local.reset_background()
    f2 = make_frame([(320, 240)])
    a = local.process(f2, timestamp=99.0)
    b = rem.process(f2, timestamp=99.0)
    check([vars(x) for x in a] == [vars(x) for x in b],
          "reset_background crossed the boundary: the first frame after it "
          "agrees, which it would not if only one model had been cleared")

    p2 = DetectorParams(**vars(params))
    p2.min_peak = 250                      # nothing in these frames is this bright
    local.set_params(p2)
    rem.set_params(p2)
    a = local.process(make_frame([(320, 240)]), timestamp=100.0)
    b = rem.process(make_frame([(320, 240)]), timestamp=100.0)
    check(a == [] and b == [],
          "set_params crossed the boundary: a min_peak nothing can reach "
          "silences BOTH detectors, so params are not being applied on one "
          "side only", f"{len(a)} vs {len(b)}")

    rem.record_rejects = True
    check(rem.record_rejects is True,
          "record_rejects is a plain attribute write on the real detector and "
          "is intercepted here, so the flag reaches the process that acts on it")

    rem.close()
    check(rem._proc is None,
          "the worker is stopped when the capture thread ends, and closing "
          "twice is safe")
    rem.close()

    # =====================================================================
    print("\n=== 4b. the five faults a second reading found ===")
    # Each of these was a real fault in the first version of this change,
    # found by reading the code rather than by any check here passing. Each
    # one is silent in use, which is why each now has a check.

    # ---- the gain map must not go through the control pipe ---------------
    # A frame-sized float32 map is 1.2 MB here and 3.7 MB on his camera,
    # against a pipe buffer of 8 KB. `send` blocks until the other end
    # reads, and the other end is asleep on a semaphore the sender has not
    # posted yet -- so the capture thread deadlocks with no timeout in the
    # path and the app presents as a camera that stopped delivering frames.
    # RED WHEN REVERTED: the suite HANGS, and the watchdog says why.
    gl = LaserDetector(params)
    gr = RemoteDetector(params)
    gr.attach_log(said.append)
    warm = make_frame([])
    gl.process(warm, timestamp=0.0)
    gr.process(warm, timestamp=0.0)             # starts the worker
    gain = np.full((480, 640), 0.5, np.float32)
    check(gain.nbytes > 8192 * 10,
          f"the gain map in this check is far larger than a pipe buffer "
          f"({gain.nbytes} bytes), so it really does exercise the fault")
    gl.set_gain_map(gain)
    gr.set_gain_map(gain)                       # the deadlock, if it is back
    a = gl.process(make_frame([(320, 240)]), timestamp=1.0)
    b = gr.process(make_frame([(320, 240)]), timestamp=1.0)
    check([vars(x) for x in a] == [vars(x) for x in b],
          "a gain map set AFTER the worker started crosses through shared "
          "memory and amplifies identically on both sides",
          f"{len(a)} vs {len(b)}")
    check(gr._gain is not None and np.array_equal(gr._gain, gain),
          "`_gain` read off the proxy is the array the worker holds, "
          "converted the way the real detector converts it")

    # ---- the instrument can tell which detector is answering -------------
    # RED WHEN REVERTED: an A/B frame-rate comparison where the worker
    # silently failed to start reads as A against A, with a healthy result.
    check(gr.detector_kind == "worker" and gr.worker_alive is True,
          "a running worker says so", f"{gr.detector_kind}, {gr.worker_alive}")
    check(gl.detector_kind == "in-process" and gl.worker_alive is False,
          "and the real detector says what IT is",
          f"{gl.detector_kind}, {gl.worker_alive}")

    # ---- the boundary is measured from the GUI's side --------------------
    # RED WHEN REVERTED: `last_process_ms` is the worker's internal time and
    # excludes the frame copy, both semaphore handoffs and the unpack, so a
    # gate reading only that number would report a split as free.
    check(gr.last_round_trip_ms > gr.last_process_ms,
          "the round trip costs MORE than the detection it contains, which is "
          "the whole point of reporting it separately",
          f"round trip {gr.last_round_trip_ms:.2f} ms vs detect "
          f"{gr.last_process_ms:.2f} ms")
    check(gl.last_round_trip_ms is None,
          "the in-process detector reports None rather than 0.0: there is no "
          "boundary, and 0.0 would read as 'measured, and free'")

    # ---- a fallback keeps telling the truth ------------------------------
    # RED WHEN REVERTED: every mirrored field freezes at the last worker
    # frame. Shots still score, so nothing looks wrong -- while detect_ms is
    # a constant, the frame index has stopped, and the capture loop adds the
    # same stale reject counts about forty times a second.
    at = gr._frame_index
    gr._fall_back("a check asked it to")
    check(gr.detector_kind == "fallback" and gr.worker_alive is False,
          "a detector that fell back says so, in the field the gate reads",
          f"{gr.detector_kind}, {gr.worker_alive}")
    check(gr._local is not None and gr._local._frame_index == at,
          "the frame index CARRIES ON across the fallback instead of jumping "
          "back to -1 mid-session", f"{at} -> {gr._local._frame_index}")
    for k, dots in enumerate(([(200, 150)], [], [(460, 330)])):
        gr.process(make_frame(dots), timestamp=10.0 + k)
    live = gr._local
    frozen = [f"{nm}: {getattr(gr, nm)!r} != {getattr(live, nm)!r}"
              for nm in SCALARS + ("last_process_ms",)
              if getattr(gr, nm) != getattr(live, nm)]
    check(not frozen and gr._frame_index == live._frame_index,
          "after the fallback EVERY mirrored field still tracks the detector "
          "that is actually running, the frame index included",
          "; ".join(frozen[:3]) or f"index {gr._frame_index}")
    fsnap = gr.snapshot(None)
    check(fsnap is not None and fsnap.frame is not None
          and fsnap.score is not None,
          "and /score still has something to report: the fallback's snapshot "
          "carries its FRAME, which the first version of it left out -- so "
          "the endpoint answered 'no frame has been processed yet' for the "
          "rest of a session that was running perfectly")
    check(gr.last_mask is not None and gr.last_score is not None,
          "the arrays are answered from the in-process detector after a "
          "fallback, not fetched from a worker that is gone")
    gr.close()

    # ---- the request header publishes its sequence number LAST -----------
    # RED WHEN REVERTED: a worker woken for a snapshot can read a NEW
    # sequence number beside the PREVIOUS frame's slot and timestamp, and
    # process one frame twice -- which can add a frame to a track.
    check(W.REQ.endswith("q") and W.REQ.index("d") < len(W.REQ) - 1,
          "`seq` is the last field of the request struct, so a torn read "
          "shows the old number and is skipped rather than the new number "
          "with stale fields behind it", W.REQ)

    # ---- the launch flag's import works from a SCRIPT ---------------------
    # RED WHEN REVERTED: `Play.cmd` and `run_camera_lab.bat` run camera_lab
    # as a script, where a relative import raises before the window exists --
    # and under pythonw that is completely invisible.
    lab_src = (HERE.parent / "src" / "lsa" / "tools" / "camera_lab.py").read_text(
        encoding="utf-8")
    check("from ..detect.remote import" not in lab_src
          and "from lsa.detect.remote import RemoteDetector" in lab_src,
          "camera_lab imports the proxy ABSOLUTELY, like every other import "
          "in a file that is run as a script")

    # =====================================================================
    print("\n=== 5. the frozen build cannot fork-bomb itself ===")
    # RED WHEN REVERTED: removing freeze_support() from the entry point. In a
    # frozen build spawn re-runs the executable, which would fall through the
    # argument dispatch and launch a second whole app, which launches a third.
    import ast
    entry_path = HERE.parent / "packaging" / "screenplink_entry.py"
    entry = entry_path.read_text(encoding="utf-8")
    tree = ast.parse(entry)
    fn = next((n for n in tree.body
               if isinstance(n, ast.FunctionDef) and n.name == "main"), None)
    first = None
    if fn is not None:
        stmts = [st for st in fn.body
                 if not (isinstance(st, ast.Expr)
                         and isinstance(st.value, ast.Constant)
                         and isinstance(st.value.value, str))]
        first = stmts[0] if stmts else None
    # PARSED, not grepped. The first version of this check split the source
    # on "def main()" and read the remainder of the DEF LINE as the first
    # statement, so it reported "-> int:" and went red against correct code.
    # A check that fails for its own reasons teaches nothing.
    is_fs = (first is not None and isinstance(first, ast.Expr)
             and isinstance(first.value, ast.Call)
             and getattr(first.value.func, "attr", None) == "freeze_support")
    check(is_fs,
          "freeze_support() is the FIRST statement in the frozen entry point, "
          "before the argument dispatch a spawned child would otherwise fall "
          "through",
          "" if first is None else ast.dump(first)[:90])

    from lsa.camera.capture import CaptureThread
    check(CaptureThread.detector_factory is LaserDetector,
          "the default is still the in-process detector: nothing about his "
          "deployed build changes until --detector-process is passed",
          CaptureThread.detector_factory.__name__)

    lab = (HERE.parent / "src" / "lsa" / "tools" / "camera_lab.py").read_text(
        encoding="utf-8")
    check("--detector-process" in lab and "RemoteDetector" in lab,
          "the launch flag exists and is wired to the proxy")
    lab_tree = ast.parse(lab)
    lab_main = next((n for n in lab_tree.body
                     if isinstance(n, ast.FunctionDef) and n.name == "main"), None)
    usage = ast.get_docstring(lab_main) or ""
    check("--detector-process" in usage and "--modetest" in usage,
          "the flag is in main()'s own usage text beside the others, so "
          "somebody reading --help can find it",
          f"{len(usage)} chars of usage")

    if FAILED:
        print(f"\nFAILED {len(FAILED)} of {CHECKS}: {FAILED}")
        return 1
    print(f"\nALL {CHECKS} CHECKS PASSED")
    return 0


if __name__ == "__main__":
    # THE GUARD IS LOAD-BEARING. See the module docstring: spawn re-imports
    # this file in every child, and without it the suite would run itself
    # recursively inside each worker it starts.
    sys.exit(main())
