"""A `LaserDetector` that runs in another process, from the GUI's side.

IT IS ATTRIBUTE-COMPATIBLE ON PURPOSE. After every frame it assigns the
same `last_*` names the real detector assigns, with the same types. So the
capture loop's fifteen reads do not change, `introspect/readonly.py`'s
allowlist does not change, and the diff in the hot path is ONE LINE: which
class gets constructed.

That is not laziness, it is the lesson of the reverted score-chain crop.
That change was faster in isolation, byte-identical over 26 planted shots,
and wrong in use -- because it altered the SHAPE of a value something else
read, and every structural check stayed green over the incoherence. The
smallest possible surface here is the point.

WHERE ATTRIBUTE COMPATIBILITY WOULD BE A TRAP, and what is done instead:

  mirrored scalars after a fallback   they are RE-MIRRORED from the
      in-process detector, through the same `FrameResult` the worker uses.
      Left alone they would freeze at the last worker frame and the capture
      loop would keep adding the same stale reject counts forty times a
      second, with shots still scoring and nothing looking wrong.
  `last_process_ms`                   the same quantity as before -- the
      detector's own time -- and it does NOT include the boundary. The
      round trip is reported separately as `last_round_trip_ms`, because a
      gate that compared the two builds on `detect_ms` alone would be
      comparing like with like and still missing the IPC.
  `last_score`, `last_mask`, `_bg`, `_recip`   fetched together through
      `snapshot()`, from one pass. Read one at a time they would be four
      fetches from four different frames with nothing saying so.
  which detector is running            `detector_kind` and `worker_alive`
      are readable, because a worker that failed to start falls back and
      the A/B measurement would quietly become A/A.

WHEN THE WORKER FAILS. It falls back to an in-process `LaserDetector`,
loudly, and keeps the game running. **It must never present as "the camera
stopped delivering frames"** -- that is the diagnosis this app already
reaches too eagerly, and a healthy camera was unplugged on its say-so once.
"""

from __future__ import annotations

import logging
import multiprocessing as mp
import struct
import threading
import time
from multiprocessing import shared_memory

import numpy as np

from .laser import (DetectorParams, DetectorSnapshot, LaserDetector,
                    roi_mask, score_image)
from . import wire
from .wire import FrameResult, RESULT_BYTES
from . import worker as W

log = logging.getLogger(__name__)

#: How long one frame may take before the worker is declared lost. At 60 fps
#: a healthy answer is under 15 ms, so this is three orders of magnitude of
#: headroom: it is a DEADLOCK detector, not a performance bar. A tighter
#: bound would turn a Windows scheduling hiccup into a fallback, and the
#: fallback costs a background model.
FRAME_TIMEOUT_S = 2.0

#: Slots in the frame ring. Two would be enough for the synchronous
#: request/response the capture loop does, but the snapshot reads the
#: PREVIOUS frame's slot while the next one is already written, so a ring of
#: two would be exactly one short the moment the instrument asked anything.
RING = 4

#: How long to wait for the worker to come up before giving up on it.
#:
#: GENEROUS ON PURPOSE. Launched from source rather than frozen, spawn
#: re-executes the app's main module in the child, so the worker imports Qt
#: and the audio stack before it reaches this module. The frozen build does
#: not: on Windows `multiprocessing` skips the main-module re-import when
#: the executable ends in `.exe`, which is the case this bound is NOT for.
START_TIMEOUT_S = 30.0


class RemoteDetector:
    """Stands in for `LaserDetector`, with the detection in another process."""

    def __init__(self, params: "DetectorParams | None" = None) -> None:
        self.params = (params or DetectorParams()).sanitized()

        #: What the instrument reports when asked which detector is running.
        #: An instance attribute, not a class one: a fallback must not change
        #: the answer for every other detector ever built in this process.
        self.detector_kind = "worker"

        # --- the mirrored surface. Same names, same defaults, same types as
        # `LaserDetector.__init__`, so a reader cannot tell them apart.
        self._frame_index = -1
        self.last_process_ms = 0.0
        self.last_candidates = 0
        self.last_rejected_roi = 0
        self.last_frame_peak = 0
        self.last_dim_peak = 0
        self.last_dim_pos: "tuple[float, float] | None" = None
        self.last_off_screen_peak = 0
        self.last_rejects: dict = {}
        self.last_halo: "tuple[int, float, float] | None" = None
        self.last_amp_gate: "tuple" = None
        self.last_big_rejected: "tuple" = None
        self.last_rejected_blobs: list = []
        self._gain: "np.ndarray | None" = None
        self._gain_scaled = None          # the worker's; see the docstring
        self._record_rejects = False

        #: THE WHOLE COST OF THE BOUNDARY, measured from this side: the
        #: memcpy, both semaphore handoffs, the detection and the unpack.
        #: `last_process_ms` is the detector's own time and excludes all of
        #: it, which is exactly how a split can look free and not be.
        self.last_round_trip_ms = 0.0

        # --- the ROI mask cache, kept here because the exposure sweep asks
        # this object for it and must not need the worker to be alive.
        self._roi_mask: "np.ndarray | None" = None
        self._roi_mask_key: "tuple | None" = None

        # --- the process and its memory
        self._proc = None
        self._ctrl = None
        # ONE LOCK OVER THE CONTROL PIPE. `/score` runs on an HTTP handler
        # thread and asks for a snapshot; the capture thread drains the same
        # pipe after every frame. A `multiprocessing.Connection` is not
        # thread safe, and worse, each side did `poll()` then an UNTIMED
        # `recv()`: whichever thread lost the race between them would block
        # in `recv()` for ever. If that thread was the capture thread, the
        # game froze with no fallback and nothing in the log.
        self._ctrl_lock = threading.RLock()
        self._work_sem = None
        self._result_sem = None
        self._shm: list = []
        self._frames = self._result = self._req = self._snap = None
        self._gain_block = None
        self._gain_bytes = 0
        self._slot_bytes = 0
        self._shape: "tuple[int, int, int] | None" = None
        self._seq = 0
        self._req_struct = struct.Struct(W.REQ)
        self.worker_info: dict = {}
        self.worker_errors: list = []

        # --- the snapshot cache, valid for exactly one frame index
        self._snap_cache: "tuple | None" = None
        self._snap_cache_index = -2

        # --- the fallback
        self._local: "LaserDetector | None" = None
        #: The last frame handed to the fallback detector, by reference. The
        #: real detector does not keep one, and `snapshot()` needs it.
        self._last_input: "np.ndarray | None" = None
        self._log = None

    # -- what the instrument asks ------------------------------------------

    @property
    def worker_alive(self) -> bool:
        """Is detection actually happening in another process RIGHT NOW?

        The A/B gate reads this. A worker that failed to start falls back
        with one line in the log, and without this the measurement would
        compare the in-process detector with itself and report a win of
        nothing.
        """
        return self._local is None and self._proc is not None

    # -- the log hook --------------------------------------------------------

    def attach_log(self, emit) -> None:
        """Where this object's own words go. `capture.py` passes `log.emit`.

        A detector with nothing to say does not provide this method, so the
        caller's `getattr` is a no-op on the real one.
        """
        self._log = emit

    def _say(self, msg: str) -> None:
        log.info(msg)
        if self._log is not None:
            try:
                self._log(msg)
            except Exception:                            # pragma: no cover
                pass

    # -- the control surface, identical to LaserDetector's -------------------

    @property
    def record_rejects(self) -> bool:
        return self._record_rejects

    @record_rejects.setter
    def record_rejects(self, on: bool) -> None:
        # A plain attribute WRITE on the real detector; the capture thread
        # does exactly that while a session is being recorded. Intercepted
        # here so the flag reaches the process that acts on it.
        self._record_rejects = bool(on)
        if self._local is not None:
            self._local.record_rejects = bool(on)
        self._send(W.CMD_RECORD_REJECTS, bool(on))

    def set_params(self, params: DetectorParams) -> None:
        new = params.sanitized()
        if (new.roi_polygon != self.params.roi_polygon
                or new.roi_margin != self.params.roi_margin
                or new.scale != self.params.scale):
            self._roi_mask = None
            self._roi_mask_key = None
        self.params = new
        if self._local is not None:
            self._local.set_params(new)
        self._send(W.CMD_PARAMS, new)

    def set_gain_map(self, gain: "np.ndarray | None") -> None:
        """Through SHARED MEMORY, never the pipe. See `worker`'s docstring.

        A frame-sized float32 map is about 3.7 MB. A pipe send that large
        BLOCKS until the other end reads it, and the other end is asleep on
        a semaphore this method has not posted yet -- so sending it that way
        deadlocks the capture thread with no timeout anywhere in the path,
        and presents as a camera that stopped delivering frames.
        """
        # Converted HERE, the way the real detector converts it, so `_gain`
        # read off this object is the same array the worker holds and not
        # whatever the caller happened to pass.
        self._gain = None if gain is None else np.asarray(gain, dtype=np.float32)
        self._gain_scaled = None
        if self._local is not None:
            self._local.set_gain_map(self._gain)
            return
        if self._proc is None:
            return                      # it will travel in `cfg` at startup
        g = self._gain
        if g is None:
            self._send(W.CMD_GAIN, None)
            return
        if int(g.nbytes) > self._gain_bytes:
            # Bigger than the block reserved for it. Rather than inventing a
            # second transport, restart the worker: `set_gain_map` already
            # discards the background model, so a restart costs nothing that
            # this call was not discarding anyway.
            self._say(f"detector worker: the gain map is {g.nbytes} bytes "
                      f"against a block of {self._gain_bytes}; restarting it "
                      f"with the map instead of sending it")
            self._shutdown()
            return
        with self._ctrl_lock:
            if self._gain_block is None:                 # pragma: no cover
                return
            a = np.ascontiguousarray(g)
            n = int(a.nbytes)
            np.ndarray(a.shape, dtype=a.dtype,
                       buffer=self._gain_block.buf[0:n])[...] = a
            self._send_locked(W.CMD_GAIN,
                              {"shape": tuple(int(v) for v in a.shape),
                               "dtype": str(a.dtype), "nbytes": n})

    def reset_background(self) -> None:
        if self._local is not None:
            self._local.reset_background()
        self._send(W.CMD_RESET_BG, None)

    # -- the pure helpers, from the one definition ---------------------------

    def _score(self, frame: "np.ndarray") -> "np.ndarray":
        """Pure, and the SAME function the hot path uses. See `score_image`."""
        return score_image(frame, self.params.mode)

    def _roi_image(self, shape: "tuple[int, int]") -> "np.ndarray | None":
        """The screen polygon as a mask, cached here. See `roi_mask`.

        Answered locally and never by the worker: the exposure sweep asks for
        it while the capture loop is stopped, and a sweep that needed a live
        worker would be a new way for the camera setup to fail.
        """
        poly = self.params.roi_polygon
        if not poly or len(poly) < 3:
            return None
        scale = self.params.scale if self.params.scale < 0.999 else 1.0
        key = (shape, poly, self.params.roi_margin, scale)
        if self._roi_mask is not None and self._roi_mask_key == key:
            return self._roi_mask
        m = roi_mask(shape, poly, self.params.roi_margin, scale)
        self._roi_mask = m
        self._roi_mask_key = key
        return m

    def _inside_roi(self, x: float, y: float) -> bool:
        """Delegated to a throwaway real detector: one definition, no cache.

        Nothing in the GUI process calls this today. It exists so that a
        future caller gets the right answer rather than an AttributeError
        that looks like the detector is broken.
        """
        d = LaserDetector(self.params)
        return d._inside_roi(x, y)

    # -- the hot path --------------------------------------------------------

    def process(self, frame: "np.ndarray", timestamp: "float | None" = None):
        """Detect in the worker. Same signature, same return, same `last_*`."""
        t_round = time.perf_counter()
        if self._local is not None:
            return self._process_local(frame, timestamp, t_round)

        shape = (int(frame.shape[0]), int(frame.shape[1]),
                 int(frame.shape[2]) if frame.ndim > 2 else 1)
        if self._proc is None or self._shape != shape:
            if self._proc is not None and self._shape != shape:
                self._say(f"detector worker: frame shape changed "
                          f"{self._shape} -> {shape}; restarting it")
                self._shutdown()
            if not self._start(shape):
                self._fall_back("it would not start")
                return self._process_local(frame, timestamp, t_round)

        ts = time.perf_counter() if timestamp is None else float(timestamp)
        slot = self._seq % RING
        n = shape[0] * shape[1] * shape[2]
        # THE ONLY COPY. ~0.3 ms for 2.76 MB, against the 4.2 ms of GIL
        # contention it removes, and it does not grow with the work.
        dst = np.ndarray(shape, dtype=np.uint8,
                         buffer=self._frames.buf[slot * self._slot_bytes:
                                                 slot * self._slot_bytes + n])
        np.copyto(dst, frame if frame.ndim > 2 else frame[:, :, None])
        del dst

        self._seq += 1
        # `seq` is the LAST field in the header, so the worker either sees the
        # whole request or none of it. See `worker.REQ`.
        self._req_struct.pack_into(self._req.buf, 0, slot, shape[0], shape[1],
                                   shape[2], 0, ts, self._seq)
        self._work_sem.release()
        # WAITING HERE IS THE WHOLE POINT: `acquire` releases the GIL, so the
        # GUI thread gets it for the duration of the detection instead of
        # taking turns with it.
        if not self._result_sem.acquire(timeout=FRAME_TIMEOUT_S):
            self._fall_back(f"it did not answer within {FRAME_TIMEOUT_S:g}s")
            return self._process_local(frame, timestamp, t_round)

        res = wire.unpack_from(self._result.buf)
        res.apply_to(self)
        self._snap_cache = None
        self._snap_cache_index = -2
        self._drain_ctrl()
        self.last_round_trip_ms = (time.perf_counter() - t_round) * 1000.0
        return res.detections

    def _process_local(self, frame, timestamp, t_round):
        """The fallback path, mirroring EVERY field it would otherwise freeze.

        Through the same `FrameResult` the worker packs, so there is one
        definition of which fields a frame produces and the fallback cannot
        quietly report fewer of them than the worker does.

        WITHOUT THIS the mirrors keep the last worker frame's values for the
        rest of the session: `detect_ms` reads as a constant, the frame index
        stops, `s.rejected_dim += rj.get("dim", 0)` adds the same stale count
        forty times a second, and the noise floor is measured from a number
        that cannot change. Shots still score, so nothing looks wrong.
        """
        det = self._local
        self._last_input = frame
        dets = det.process(frame, timestamp=timestamp)
        FrameResult.read_from(det, dets).apply_to(self)
        self.last_round_trip_ms = (time.perf_counter() - t_round) * 1000.0
        return dets

    # -- the arrays, fetched together or not at all --------------------------

    def snapshot(self, frame: "np.ndarray | None" = None):
        """A `DetectorSnapshot`, from ONE pass, or None.

        `frame` is ignored: the worker returns the frame IT processed, which
        is the one that produced the rest of the answer. The in-process
        detector reads the capture thread's latest frame and compares frame
        indices to notice when that straddled two passes; here there is
        nothing to straddle, because the worker copies its own state between
        frames with nothing in flight.
        """
        if self._local is not None:
            # The real detector's own answer, so the fallback reports the
            # same shape of thing rather than None for ever.
            return self._local.snapshot(self._last_input)
        snap = self._fetch_snapshot()
        if snap is None:
            return None
        arrays, meta = snap
        f = arrays.get("frame")
        score = arrays.get("score")
        if f is None or score is None:
            return None
        return DetectorSnapshot(f, score, arrays.get("bg"), arrays.get("recip"),
                                int(meta["frame_index"]),
                                bool(meta["consistent"]),
                                int(meta.get("candidates", 0)))

    @property
    def last_score(self):
        return self._array("score")

    @property
    def last_mask(self):
        return self._array("mask")

    @property
    def _bg(self):
        return self._array("bg")

    @property
    def _recip(self):
        return self._array("recip")

    def _array(self, name: str):
        if self._local is not None:
            det = self._local
            return {"score": det.last_score, "mask": det.last_mask,
                    "bg": det._bg, "recip": det._recip}.get(name)
        snap = self._fetch_snapshot()
        if snap is None:
            return None
        return snap[0].get(name)

    def _fetch_snapshot(self):
        """One round trip, cached for the frame it belongs to.

        The cache is keyed on `_frame_index` and dropped by `process()`, so
        several reads within one frame are one fetch and CONSISTENT, while a
        read in the next frame is a new fetch. A cache that outlived its
        frame would be the stale-array fault this whole module is written
        around.
        """
        if self._proc is None:
            return None
        if self._snap_cache is not None and self._snap_cache_index == self._frame_index:
            return self._snap_cache
        try:
            with self._ctrl_lock:
                if self._ctrl is None or self._proc is None:
                    return None
                self._ctrl.send((W.CMD_SNAPSHOT, None))
                self._work_sem.release()
                meta = self._await_ctrl("snapshot", FRAME_TIMEOUT_S)
        except Exception as exc:                         # pragma: no cover
            self._say(f"detector worker: snapshot failed ({exc!r})")
            return None
        if meta is None:
            self._say("detector worker: no snapshot came back")
            return None
        arrays = {}
        buf = self._snap.buf
        for a in meta.get("arrays", ()):
            off, nb = int(a["offset"]), int(a["nbytes"])
            dt = np.dtype(a["dtype"])
            arr = np.frombuffer(buf, dtype=dt, count=nb // dt.itemsize,
                                offset=off).reshape(a["shape"])
            # A COPY, always. A view into shared memory would change under
            # the reader the moment the worker served another snapshot, and
            # `np.frombuffer` on a shared buffer is read-only anyway, which
            # downstream cv2 calls do not expect.
            arrays[a["name"]] = np.array(arr, copy=True)
        if meta.get("truncated"):
            self._say("detector worker: the snapshot block was too small for "
                      f"{', '.join(meta['truncated'])}")
        self._snap_cache = (arrays, meta)
        self._snap_cache_index = self._frame_index
        return self._snap_cache

    # -- lifecycle -----------------------------------------------------------

    def _start(self, shape) -> bool:
        n = shape[0] * shape[1] * shape[2]
        # 64-byte slack per slot so a slot boundary is cache-line aligned.
        self._slot_bytes = (n + 63) & ~63
        # Six arrays of frame size covers frame + score + mask + two float32
        # maps at full resolution with room over; `_serve_snapshot` reports
        # anything that still would not fit rather than dropping it quietly.
        snap_bytes = max(n * 6, 8 << 20)
        # A frame-sized float32 map, with slack. The gain map is measured per
        # camera pixel, so this is its natural size.
        self._gain_bytes = shape[0] * shape[1] * 4 + 4096
        proc = None
        try:
            self._frames = shared_memory.SharedMemory(
                create=True, size=self._slot_bytes * RING)
            self._result = shared_memory.SharedMemory(
                create=True, size=max(RESULT_BYTES, 4096))
            self._req = shared_memory.SharedMemory(
                create=True, size=W.REQ_BYTES)
            self._snap = shared_memory.SharedMemory(
                create=True, size=snap_bytes)
            self._gain_block = shared_memory.SharedMemory(
                create=True, size=self._gain_bytes)
            self._shm = [self._frames, self._result, self._req, self._snap,
                         self._gain_block]

            ctx = mp.get_context("spawn")
            self._ctrl, child_ctrl = ctx.Pipe(duplex=True)
            self._work_sem = ctx.Semaphore(0)
            self._result_sem = ctx.Semaphore(0)
            cfg = {
                "frames": self._frames.name,
                "result": self._result.name,
                "req": self._req.name,
                "snap": self._snap.name,
                "gain_block": self._gain_block.name,
                "slot_bytes": self._slot_bytes,
                "ring": RING,
                "params": self.params,
                "gain": self._gain,
                "record_rejects": self._record_rejects,
            }
            proc = ctx.Process(
                target=W._child,
                args=(cfg, child_ctrl, self._work_sem, self._result_sem),
                name="lsa-detector", daemon=True)
            proc.start()
            child_ctrl.close()    # this end is the child's now

            # `self._proc` IS NOT PUBLISHED UNTIL IT IS READY. Assigning it
            # before this point let an HTTP thread past the `_proc is None`
            # guard during startup, where it could take the "ready" message
            # off the pipe -- leaving `_start` to time out and fall back on a
            # worker that was perfectly healthy -- or post the work semaphore
            # for a frame that did not exist, which desynchronises the result
            # semaphore for the rest of the session.
            with self._ctrl_lock:
                info = self._await_ctrl("ready", START_TIMEOUT_S)
            if info is None:
                self._say("detector worker: it never reported ready")
                self._proc = proc
                self._shutdown()
                return False
            self._proc = proc
            self.worker_info = info
            self._shape = shape
            self._seq = 0
            self._say(
                f"detector worker up: pid {info.get('pid')}, "
                f"switch interval {info.get('switch_interval_s', 0) * 1000:.2f} ms, "
                f"{info.get('opencv_threads')} OpenCV threads, "
                f"{shape[1]}x{shape[0]} frames in a ring of {RING}")
            if float(info.get("switch_interval_s", 1.0)) > 0.001:
                # CHECKED, not assumed. Windows has no fork, so `_env` ran
                # again in the child; if the import order broke there, the
                # worker is running at Python's 5 ms default and this build
                # would quietly lose most of what the split is for.
                self._say("detector worker: WARNING its switch interval is "
                          "Python's default, so lsa._env did not run there")
            return True
        except Exception as exc:
            self._say(f"detector worker: could not start it ({exc!r})")
            self._proc = proc
            self._shutdown()
            return False

    def _send(self, cmd: str, payload) -> None:
        with self._ctrl_lock:
            self._send_locked(cmd, payload)

    def _send_locked(self, cmd: str, payload) -> None:
        """Caller holds `_ctrl_lock`. Nothing large goes through here."""
        if self._ctrl is None or self._proc is None:
            return
        try:
            self._ctrl.send((cmd, payload))
            self._work_sem.release()
        except Exception as exc:                         # pragma: no cover
            self._say(f"detector worker: {cmd} did not reach it ({exc!r})")

    def _await_ctrl(self, kind: str, timeout: float):
        """Wait for one named message, keeping anything else that arrives.

        THE CALLER HOLDS `_ctrl_lock`. Without it two threads could sit in
        `poll()` and then race into `recv()`, and the loser would block
        there with no timeout at all.
        """
        deadline = time.monotonic() + timeout
        while True:
            left = deadline - time.monotonic()
            if left <= 0:
                return None
            if not self._ctrl.poll(left):
                return None
            tag, payload = self._ctrl.recv()
            if tag == kind:
                return payload
            self._note(tag, payload)

    def _drain_ctrl(self) -> None:
        """Pick up anything the worker said, without ever blocking a frame.

        NON-BLOCKING ON THE LOCK. This runs on the capture thread after
        every frame; if an HTTP thread is mid-snapshot it simply skips, and
        the next frame drains whatever is left. Waiting here would put an
        endpoint's timeout on the hot path, and taking the pipe without the
        lock would steal that endpoint's reply.
        """
        if not self._ctrl_lock.acquire(blocking=False):
            return
        try:
            while self._ctrl is not None and self._ctrl.poll():
                tag, payload = self._ctrl.recv()
                self._note(tag, payload)
        except Exception:                                # pragma: no cover
            pass
        finally:
            self._ctrl_lock.release()

    def _note(self, tag: str, payload) -> None:
        if tag in ("frame_error", "fatal", "error"):
            self.worker_errors.append({"tag": tag, "payload": payload})
            self._say(f"detector worker reported {tag}: {payload}")

    def _fall_back(self, why: str) -> "LaserDetector":
        """Give up on the worker and detect in this process, loudly.

        NOT SILENT, and not disguised. The one thing this must never do is
        look like a camera fault: the app blames the camera too readily
        already, and a healthy one was unplugged on its say-so.
        """
        self._say(f"detector worker: FALLING BACK to in-process detection "
                  f"because {why}. Detection continues; the frame rate will "
                  f"be what it was before the split, and the background "
                  f"model starts again from this frame.")
        at = self._frame_index
        self._shutdown()
        det = LaserDetector(self.params)
        if self._gain is not None:
            det.set_gain_map(self._gain)
        det.record_rejects = self._record_rejects
        # CARRY THE COUNTER ON. The capture loop and the instrument both
        # read this index; letting it jump back to -1 mid-session would make
        # /score and the preview look like they had straddled a pass.
        det._frame_index = at
        self._local = det
        self.detector_kind = "fallback"
        return det

    def _shutdown(self) -> None:
        proc, self._proc = self._proc, None
        if proc is not None:
            try:
                with self._ctrl_lock:
                    if self._ctrl is not None:
                        self._ctrl.send((W.CMD_STOP, None))
                        if self._work_sem is not None:
                            self._work_sem.release()
                proc.join(timeout=2.0)
            except Exception:                            # pragma: no cover
                pass
            if proc.is_alive():                          # pragma: no cover
                # Asked first, and only then ended. The app's own rule about
                # never force-killing applies to the app; this is a child of
                # ours that was told to stop and did not.
                proc.terminate()
                proc.join(timeout=2.0)
        if self._ctrl is not None:
            try:
                self._ctrl.close()
            except Exception:                            # pragma: no cover
                pass
        self._ctrl = None
        # DROP OUR OWN VIEWS FIRST. `close` on a block this process still
        # holds a memoryview of raises BufferError, and swallowing that left
        # the mapping alive for the life of the process.
        self._snap_cache = None
        self._snap_cache_index = -2
        for shm in self._shm:
            try:
                shm.close()
            except BufferError as exc:                   # pragma: no cover
                self._say(f"detector worker: a reader still holds "
                          f"{shm.name}; it will be freed when that read ends "
                          f"({exc!r})")
                continue
            except Exception:                            # pragma: no cover
                pass
            try:
                shm.unlink()
            except Exception:                            # pragma: no cover
                pass
        self._shm = []
        self._frames = self._result = self._req = self._snap = None
        self._gain_block = None
        self._work_sem = self._result_sem = None
        self._shape = None

    def close(self) -> None:
        """Stop the worker. Safe to call twice, and safe if it never started."""
        self._shutdown()
