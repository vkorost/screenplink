"""The detector, running in a process of its own.

WHY THIS EXISTS, with the measurement. Same camera, same room, same
settings, three minutes apart, on 2026-12-15:

    screen                 samples   detect median   p95     fps    loop
    Clay Pigeon, animating     199         11.99   17.96    39.3   21.96
    the menu, still             11          7.79    9.85    44.0   16.24

**The drawing costs the detector 4.2 ms of every frame.** Both threads run
Python and there is one lock. `sys.setswitchinterval(0.0002)` in `_env`
already took that from 1454 ms to 7.48 ms under a synthetic paint load --
the cheap nine tenths -- but it shortens the turns rather than removing
them. A process boundary removes the question.

And frame rate is not cosmetic here: `min_frames` is 2, a trigger pull is a
~40-100 ms pulse, and the number of camera frames inside that pulse IS the
margin that makes a shot register. 39 fps against a healthy band of 45-60
is near the cliff.

WHAT RUNS HERE. The genuine `LaserDetector`, unmodified, with its own
background model and its own gain map. Nothing about detection is
reimplemented: this module is a loop, a memory layout and nothing else.
`lsa.detect` imports no Qt (CLAUDE.md section 6), so this process starts in
well under a second and cannot touch the GUI.

WINDOWS HAS NO FORK. The child re-imports, so `lsa/__init__.py` runs again
and `_env` sets `OPENCV_VIDEOIO_MSMF_ENABLE_HW_TRANSFORMS` and the switch
interval here too. That is correct, and it is CHECKED rather than assumed:
the worker reports its own switch interval and OpenCV thread count in its
first log line, so a build where the import order broke says so instead of
quietly running at 5 ms.

NOTHING LARGE CROSSES THE CONTROL PIPE, and that is a correctness rule
rather than a performance one. A `multiprocessing` pipe on Windows has an
8 KB buffer and `send` BLOCKS until a reader drains the rest; the only
reader is this loop, which is asleep on the work semaphore until the
sender posts it. A 3.7 MB gain map sent that way deadlocks the capture
thread with no timeout anywhere, and presents as a camera that stopped.
The gain map therefore travels through shared memory like the frames, and
the pipe carries only its shape.
"""

from __future__ import annotations

import struct
import sys
import traceback
from multiprocessing import parent_process, shared_memory

# `lsa` first, so `_env` runs before cv2 is imported anywhere. Importing
# `laser` would do it by package initialisation anyway; naming it here means
# a future edit cannot reorder it away without reading this line.
import lsa  # noqa: F401
import numpy as np

from .laser import LaserDetector
from .wire import FrameResult, RESULT_BYTES, pack_into

#: Commands the GUI sends over the control pipe. Strings rather than ints:
#: these cross a boundary at a rate of a few per session, and a log holding
#: `("gain", ...)` is worth more than one holding `(2, ...)`.
CMD_PARAMS = "params"
CMD_GAIN = "gain"
CMD_RESET_BG = "reset_bg"
CMD_RECORD_REJECTS = "record_rejects"
CMD_SNAPSHOT = "snapshot"
CMD_STOP = "stop"
CMD_PING = "ping"

#: The request header the GUI writes into shared memory before posting the
#: work semaphore.
#:
#: `seq` IS LAST, AND THAT IS THE POINT. `struct.pack_into` fills the fields
#: in order, so a worker that wakes for something else and reads this header
#: while the GUI is mid-write sees either the OLD sequence number -- and
#: skips, because it equals the last one it handled -- or the new one, by
#: which time every field in front of it is already written. Putting `seq`
#: first made a torn read possible to misinterpret: a new sequence number
#: beside the previous frame's slot, which would process one frame twice and
#: could add a frame to a track.
#:
#: THE TIMESTAMP CROSSES EXPLICITLY. `perf_counter` happens to share an
#: epoch across processes on Windows, and relying on that would be the kind
#: of assumption this project pays for. The capture loop already passes
#: `timestamp=now` into `process()`; it keeps passing its own clock's value
#: and the worker stamps with it verbatim, so a detection's timestamp means
#: exactly what it meant before.
REQ = "<iiiiidq"          # slot, h, w, channels, reserved, timestamp, seq
REQ_BYTES = 64

#: How long the worker sleeps before looking up to see whether its parent is
#: still there. A frame answers the semaphore immediately, so this costs
#: nothing while the game is running; it exists for the case where the app
#: went away without saying so.
#:
#: IT HAS TO EXIST. The normal exit path is `os._exit(0)`, which skips
#: multiprocessing's daemon cleanup, and `close()` is only reached if the
#: capture thread's `run()` returns -- not when it is stuck in `cap.read()`.
#: Without this the worker outlives the app as a windowless process holding
#: the install's files open, where the next deploy finds them locked and
#: `stop_lab.ps1` cannot see it because it looks for windows.
PARENT_CHECK_S = 2.0


def _attach(name: str) -> "shared_memory.SharedMemory":
    return shared_memory.SharedMemory(name=name, create=False)


def worker_main(cfg: dict, ctrl, work_sem, result_sem) -> None:
    """The worker's whole life. Returns only when told to stop or on error.

    Every failure in here is reported up the control pipe and then ends the
    process cleanly. **A wedged worker must never look like "the camera
    stopped delivering frames"** -- that is the diagnosis this app already
    reaches too eagerly, and it cost a session the last time a healthy
    camera was blamed. The proxy watches for silence and says what it is.
    """
    req_s = struct.Struct(REQ)
    shm_frames = shm_result = shm_req = shm_snap = shm_gain = None
    parent = parent_process()
    try:
        shm_frames = _attach(cfg["frames"])
        shm_result = _attach(cfg["result"])
        shm_req = _attach(cfg["req"])
        shm_snap = _attach(cfg["snap"])
        shm_gain = _attach(cfg["gain_block"])

        slot_bytes = int(cfg["slot_bytes"])
        ring = int(cfg["ring"])
        det = LaserDetector(cfg["params"])
        gain = cfg.get("gain")
        if gain is not None:
            det.set_gain_map(gain)
        det.record_rejects = bool(cfg.get("record_rejects", False))

        import cv2
        ctrl.send(("ready", {
            "pid": __import__("os").getpid(),
            # CHECKED, not assumed: see the module docstring.
            "switch_interval_s": sys.getswitchinterval(),
            "opencv_threads": cv2.getNumThreads(),
            "result_bytes": RESULT_BYTES,
        }))

        result_view = shm_result.buf
        req_view = shm_req.buf
        # STARTS AT 0, NOT -1, because the request block starts zero-filled.
        # At -1 the first spurious wake -- a control command before any frame
        # has been sent -- would read seq 0, call it new, and process a 0x0
        # frame; it would then post the result semaphore for a frame nobody
        # asked for, and from that moment every `acquire` in the GUI would
        # return the PREVIOUS frame's result immediately. Every hole would be
        # one frame late and the loop would no longer be waiting for the
        # detection it reports.
        last_seq = 0
        want_snapshot = 0
        # WHICH SLOT THE LAST COMPLETED PASS READ, and its shape. The
        # snapshot needs the frame that produced `last_score`, and by the
        # time a snapshot is serviced the REQUEST header already names the
        # NEXT frame -- the GUI wrote it and posted before this pass woke.
        # Reading the frame from the request would hand the endpoint frame
        # N+1 beside frame N's score, with every other field agreeing: the
        # reverted score-chain crop's exact failure, one array from the
        # wrong pass and nothing saying so. The ring is why N survives.
        done_slot, done_h, done_w, done_ch = -1, 0, 0, 0

        while True:
            if not work_sem.acquire(timeout=PARENT_CHECK_S):
                if parent is not None and not parent.is_alive():
                    break
                continue

            # --- control first, and ALL of it. A command posted while the
            # worker was mid-frame is serviced here, before the next frame,
            # so params never apply to a frame the GUI thought they did not.
            stop = False
            while ctrl.poll():
                cmd, payload = ctrl.recv()
                if cmd == CMD_PARAMS:
                    det.set_params(payload)
                elif cmd == CMD_GAIN:
                    det.set_gain_map(_read_gain(shm_gain, payload))
                elif cmd == CMD_RESET_BG:
                    det.reset_background()
                elif cmd == CMD_RECORD_REJECTS:
                    det.record_rejects = bool(payload)
                elif cmd == CMD_SNAPSHOT:
                    # COUNTED, not flagged. Two requests arriving in one wake
                    # used to collapse into one reply, which left the second
                    # asker waiting out its whole timeout -- and if that asker
                    # was the capture thread, that is a two second stall in
                    # the game.
                    want_snapshot += 1
                elif cmd == CMD_PING:
                    ctrl.send(("pong", det._frame_index))
                elif cmd == CMD_STOP:
                    stop = True
                else:                                    # pragma: no cover
                    ctrl.send(("error", f"unknown command {cmd!r}"))
            if stop:
                break

            while want_snapshot > 0:
                want_snapshot -= 1
                _serve_snapshot(ctrl, det, shm_snap, shm_frames, slot_bytes,
                                ring, done_slot, done_h, done_w, done_ch)

            slot, h, w, ch, _res, ts, seq = req_s.unpack_from(req_view, 0)
            if seq == last_seq or seq <= 0:
                # A wake with no new frame: a control command, or a spurious
                # post. Processing the old slot again would double-count a
                # shot, which is the phantom this project just finished
                # fixing from the other end.
                continue
            last_seq = seq

            base = slot * slot_bytes
            frame = np.ndarray((h, w, ch), dtype=np.uint8,
                               buffer=shm_frames.buf[base:base + h * w * ch])
            try:
                dets = det.process(frame, timestamp=ts)
                res = FrameResult.read_from(det, dets)
                try:
                    pack_into(result_view, res)
                except Exception as exc:
                    # THE SHOTS SURVIVE A DIAGNOSTIC THAT DOES NOT. The
                    # reject rows are recording-only evidence; the detections
                    # are the game. Dropping the frame outright because a
                    # reject row would not pack was reporting "saw nothing",
                    # which at the firing line is indistinguishable from a
                    # miss.
                    ctrl.send(("frame_error", {
                        "seq": seq, "error": repr(exc),
                        "note": "retried without the reject rows"}))
                    res.rejected_blobs = []
                    pack_into(result_view, res)
            except Exception as exc:                     # pragma: no cover
                ctrl.send(("frame_error", {
                    "seq": seq, "error": repr(exc),
                    "traceback": traceback.format_exc()}))
                empty = FrameResult(frame_index=int(det._frame_index))
                pack_into(result_view, empty)
            finally:
                del frame            # drop the view before the slot is reused
                done_slot, done_h, done_w, done_ch = slot, h, w, ch
                result_sem.release()

    except Exception as exc:                             # pragma: no cover
        try:
            ctrl.send(("fatal", {"error": repr(exc),
                                 "traceback": traceback.format_exc()}))
        except Exception:
            pass
    finally:
        for shm in (shm_frames, shm_result, shm_req, shm_snap, shm_gain):
            if shm is not None:
                try:
                    shm.close()
                except Exception:                        # pragma: no cover
                    pass


def _read_gain(shm_gain, meta):
    """The gain map, out of shared memory. See the module docstring.

    `meta` is None for "no map", else the shape and dtype of the bytes
    already sitting in the gain block. A COPY is taken: the block is reused
    by the next `set_gain_map`, and the detector keeps what it is given.
    """
    if not meta:
        return None
    dt = np.dtype(meta["dtype"])
    n = int(meta["nbytes"])
    arr = np.frombuffer(shm_gain.buf, dtype=dt, count=n // dt.itemsize,
                        offset=0).reshape(meta["shape"])
    return np.array(arr, copy=True)


def _serve_snapshot(ctrl, det, shm_snap, shm_frames, slot_bytes, ring,
                    slot: int, h: int, w: int, ch: int) -> None:
    """Copy this pass's state into the snapshot block, atomically by design.

    THE WHOLE REASON THE SPLIT IS SAFE FOR THE INSTRUMENT. This runs between
    frames: the previous `process()` has returned and the next has not
    started, so `last_score`, `_bg`, `_recip` and the frame that produced
    them are one coherent set and nothing can change them while they are
    copied. The in-process detector can only RETRY a read and notice when it
    straddled two passes; here there is nothing to straddle.

    The bulk never crosses the pipe. Only the directory does -- a few
    hundred bytes naming where each array sits in shared memory, its shape
    and its dtype -- so a 15 MB answer costs one memcpy and no pickling.
    """
    base = slot * slot_bytes
    nbytes_frame = h * w * ch
    frame = None
    if 0 <= slot < ring and nbytes_frame and nbytes_frame <= slot_bytes:
        frame = np.ndarray((h, w, ch), dtype=np.uint8,
                           buffer=shm_frames.buf[base:base + nbytes_frame])

    want = [("frame", frame),
            ("score", det.last_score),
            ("mask", det.last_mask),
            ("bg", det._bg),
            ("recip", det._recip)]

    directory: list[dict] = []
    off = 0
    cap = len(shm_snap.buf)
    truncated: list[str] = []
    for name, arr in want:
        if arr is None:
            continue
        a = np.ascontiguousarray(arr)
        n = int(a.nbytes)
        # 64-byte alignment, so every array starts where numpy likes it.
        off = (off + 63) & ~63
        if off + n > cap:
            # SAID, never silent. A missing array in the answer is a fact
            # the endpoint reports; a wrong one would be a lie.
            truncated.append(name)
            continue
        # ONE copy, straight into the block. `a.tobytes()` followed by a
        # slice assignment was TWO copies of the same megabytes, and the
        # second one landed on the next frame's latency while being absent
        # from every timing the instrument reports.
        np.ndarray(a.shape, dtype=a.dtype,
                   buffer=shm_snap.buf[off:off + n])[...] = a
        directory.append({"name": name, "offset": off, "nbytes": n,
                          "shape": tuple(int(v) for v in a.shape),
                          "dtype": str(a.dtype)})
        off += n

    ctrl.send(("snapshot", {
        "frame_index": int(det._frame_index),
        # The count that belongs to THESE arrays, so /score can invert the
        # background update with the rate that was actually used. See
        # `DetectorSnapshot`.
        "candidates": int(det.last_candidates),
        "arrays": directory,
        "truncated": truncated,
        # Atomic by construction, not by retry. The endpoint reports this
        # the same way it reported the index comparison it replaces.
        "consistent": True,
    }))


def _child(cfg, ctrl, work_sem, result_sem):            # pragma: no cover
    """The spawn entry point. Thin on purpose: see `worker_main`."""
    try:
        worker_main(cfg, ctrl, work_sem, result_sem)
    except KeyboardInterrupt:
        pass
