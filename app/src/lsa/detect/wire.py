"""What one processed frame looks like as bytes, and nothing else.

THE ONE DEFINITION OF THE BOUNDARY. `worker.py` packs with it and
`remote.py` unpacks with it, so the layout cannot be described twice and
drift -- which is how `Probe.bar()` came apart from `_on_noise_measured`
and let the dimmest dot on the table win (RULES C14).

**Nothing here imports cv2, Qt or anything from `lsa` but `laser`.** The
worker process re-imports whatever this module pulls in, on a platform
with no fork, so every import here is paid again in the worker's startup.

WHY A FIXED LAYOUT AND NOT PICKLE. A pickle round-trip of the detections
and fifteen scalars measures tens of microseconds and allocates; more to
the point it is where naive multiprocessing loses what it gains, because
the cost grows with what you send and nobody notices a field being added.
`struct.pack_into` on a preallocated buffer is a fixed cost that shows up
in a measurement rather than hiding in one.

WHY IT REFUSES RATHER THAN TRUNCATES. Every bound here (`MAX_DETECTIONS`,
`MAX_REJECT_ROWS`, the reason vocabulary) raises on overflow instead of
dropping the overflow quietly. A detector that silently reported three of
four hits would be the worst bug this project could ship, and it would
look exactly like the phantom-shot fault from the other direction: the
instrument green, the shot gone.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, field, fields

from .laser import Detection, REJECT_ROWS_PER_FRAME

# `_blobs` keeps at most `p.max_blobs` detections and `max_blobs` is a
# parameter, so the cap here is deliberately far above any sane value of it
# (the default is 4, two guns plus headroom). It exists so a runaway cannot
# write past the buffer, not as a policy about how many shots may be seen.
MAX_DETECTIONS = 64
MAX_REJECT_ROWS = REJECT_ROWS_PER_FRAME

# The reject-reason vocabulary, in the order `_blobs` can emit them. A code
# is a position in this tuple, so APPENDING a reason is safe and REORDERING
# is not -- and an unknown reason raises rather than packing as the first
# one, because a reason mapped to the wrong name is a diagnostic that lies.
REJECT_REASONS: tuple[str, ...] = (
    "big", "amp_area", "shape", "dim", "roi", "halo", "max_blobs",
)
_REASON_CODE = {name: i for i, name in enumerate(REJECT_REASONS)}

# The six counters `_blobs` initialises its `rejects` dict with. Packed by
# POSITION, so the dict the proxy rebuilds has exactly the keys the real
# detector's has -- no more, so a reader cannot come to depend on a key the
# real detector would not have produced, and no fewer, so `.get()` is not
# quietly answering 0 for a counter that was really counting.
REJECT_COUNTERS: tuple[str, ...] = (
    "area", "shape", "dim", "roi", "amp_area", "halo",
)

# --- the layout ------------------------------------------------------------
#
# Little-endian throughout and explicitly sized: the worker is the same
# interpreter on the same machine, but '=' alignment padding is the kind of
# thing that differs under a frozen build and would be found as corrupt
# detections rather than as a layout error.

_HEAD = struct.Struct(
    "<"
    "q"      # frame_index
    "d"      # process_ms
    "i"      # candidates           (last_candidates)
    "i"      # frame_peak
    "i"      # dim_peak
    "i"      # off_screen_peak
    "i"      # rejected_roi
    "i"      # n_detections
    "i"      # n_reject_rows
    "I"      # flags: which optional tuples are present
    "6i"     # the rejects dict, by REJECT_COUNTERS position
    "2d"     # dim_pos            (flag bit 0)
    "5d"     # amp_gate           (flag bit 1)
    "3d"     # halo               (flag bit 2)
    "4d"     # big_rejected       (flag bit 3)
)

# x, y, area, peak, frame_index, timestamp, nx, ny, width, height, elongation.
# `peak` and `frame_index` are integers in `Detection` and are kept integers
# here: a peak that came back as 83.0 would print differently in the CSV the
# recorder writes, and that CSV is read by `replay.py` as ground truth.
_DET = struct.Struct("<dddqqdddddd")

# reason code, x, y, peak, area, w, h, elongation -- the 8-tuple `_blobs`
# appends, with the reason as a code. `peak` stays an integer for the same
# reason as above: `rejected.csv` is evidence.
_REJ = struct.Struct("<iddqdddd")

FLAG_DIM_POS = 1 << 0
FLAG_AMP_GATE = 1 << 1
FLAG_HALO = 1 << 2
FLAG_BIG_REJECTED = 1 << 3

#: How many bytes one packed result can need, at most. The proxy and the
#: worker both size their shared buffer from this, so neither can be built
#: against a different idea of how big a result is.
RESULT_BYTES = (_HEAD.size + MAX_DETECTIONS * _DET.size
                + MAX_REJECT_ROWS * _REJ.size)


@dataclass
class FrameResult:
    """Everything one `LaserDetector.process()` call produces but the images.

    The field names are the detector's own `last_*` names with the prefix
    dropped, so `remote.py` can assign them back by name and the round-trip
    test can enumerate them from this class rather than from a list some
    future field would not be added to.
    """

    frame_index: int = -1
    process_ms: float = 0.0
    candidates: int = 0
    frame_peak: int = 0
    dim_peak: int = 0
    off_screen_peak: int = 0
    rejected_roi: int = 0
    dim_pos: "tuple[float, float] | None" = None
    amp_gate: "tuple[float, float, float, float, float] | None" = None
    halo: "tuple[int, float, float] | None" = None
    big_rejected: "tuple[int, float, float, float] | None" = None
    rejects: dict = field(default_factory=dict)
    detections: list = field(default_factory=list)
    rejected_blobs: list = field(default_factory=list)

    @classmethod
    def field_names(cls) -> tuple[str, ...]:
        """For the round-trip test, so a new field is covered by existing code."""
        return tuple(f.name for f in fields(cls))

    @classmethod
    def read_from(cls, det, dets) -> "FrameResult":
        """Scrape a real `LaserDetector` after `process()`. The worker's side.

        `dets` is what `process()` RETURNED, not something read back off the
        detector: the detector keeps no `last_detections`, and inventing one
        here would be a second definition of the frame's answer.
        """
        return cls(
            frame_index=int(det._frame_index),
            process_ms=float(det.last_process_ms),
            candidates=int(det.last_candidates),
            frame_peak=int(det.last_frame_peak),
            dim_peak=int(det.last_dim_peak),
            off_screen_peak=int(det.last_off_screen_peak),
            rejected_roi=int(det.last_rejected_roi),
            dim_pos=det.last_dim_pos,
            amp_gate=det.last_amp_gate,
            halo=det.last_halo,
            big_rejected=det.last_big_rejected,
            rejects=dict(det.last_rejects or {}),
            detections=list(dets),
            rejected_blobs=list(det.last_rejected_blobs or []),
        )

    def apply_to(self, obj) -> None:
        """Assign the detector's `last_*` names onto the proxy. The GUI's side.

        EVERY field, every frame. A field left unassigned would read as the
        previous frame's value, silently and for ever -- the same shape as
        the reverted score-chain crop, where a stale array was stretched
        over a live frame with every structural check green.
        """
        obj._frame_index = self.frame_index
        obj.last_process_ms = self.process_ms
        obj.last_candidates = self.candidates
        obj.last_frame_peak = self.frame_peak
        obj.last_dim_peak = self.dim_peak
        obj.last_off_screen_peak = self.off_screen_peak
        obj.last_rejected_roi = self.rejected_roi
        obj.last_dim_pos = self.dim_pos
        obj.last_amp_gate = self.amp_gate
        obj.last_halo = self.halo
        obj.last_big_rejected = self.big_rejected
        obj.last_rejects = self.rejects
        obj.last_rejected_blobs = self.rejected_blobs


def pack_into(buf, res: "FrameResult") -> int:
    """Write `res` into `buf`; returns how many bytes were used."""
    dets = res.detections
    rows = res.rejected_blobs
    if len(dets) > MAX_DETECTIONS:
        raise ValueError(
            f"{len(dets)} detections in one frame, over the wire's cap of "
            f"{MAX_DETECTIONS}. Raise MAX_DETECTIONS on BOTH sides; it is "
            f"never correct to drop one.")
    if len(rows) > MAX_REJECT_ROWS:
        raise ValueError(
            f"{len(rows)} reject rows, over the wire's cap of "
            f"{MAX_REJECT_ROWS} (REJECT_ROWS_PER_FRAME).")

    flags = 0
    dim_pos = res.dim_pos
    amp = res.amp_gate
    halo = res.halo
    big = res.big_rejected
    if dim_pos is not None:
        flags |= FLAG_DIM_POS
    if amp is not None:
        flags |= FLAG_AMP_GATE
    if halo is not None:
        flags |= FLAG_HALO
    if big is not None:
        flags |= FLAG_BIG_REJECTED
    rj = res.rejects or {}

    _HEAD.pack_into(
        buf, 0,
        int(res.frame_index), float(res.process_ms), int(res.candidates),
        int(res.frame_peak), int(res.dim_peak), int(res.off_screen_peak),
        int(res.rejected_roi), len(dets), len(rows), flags,
        *(int(rj.get(k, 0)) for k in REJECT_COUNTERS),
        *(dim_pos if dim_pos is not None else (0.0, 0.0)),
        *(amp if amp is not None else (0.0,) * 5),
        *(halo if halo is not None else (0.0,) * 3),
        *(big if big is not None else (0.0,) * 4),
    )
    off = _HEAD.size
    for d in dets:
        _DET.pack_into(buf, off, d.x, d.y, d.area, int(d.peak),
                       int(d.frame_index), d.timestamp, d.nx, d.ny,
                       d.width, d.height, d.elongation)
        off += _DET.size
    for row in rows:
        why = row[0]
        code = _REASON_CODE.get(why)
        if code is None:
            raise ValueError(
                f"reject reason {why!r} is not in REJECT_REASONS. Add it to "
                f"the END of that tuple on both sides; a reason packed as "
                f"the wrong code is a diagnostic that lies.")
        _REJ.pack_into(buf, off, code, float(row[1]), float(row[2]),
                       int(row[3]), float(row[4]), float(row[5]),
                       float(row[6]), float(row[7]))
        off += _REJ.size
    return off


def unpack_from(buf) -> "FrameResult":
    """Read back what `pack_into` wrote."""
    (frame_index, process_ms, candidates, frame_peak, dim_peak,
     off_screen_peak, rejected_roi, n_dets, n_rows, flags,
     c_area, c_shape, c_dim, c_roi, c_amp, c_halo,
     dp0, dp1,
     a0, a1, a2, a3, a4,
     h0, h1, h2,
     b0, b1, b2, b3) = _HEAD.unpack_from(buf, 0)

    off = _HEAD.size
    dets = []
    for _ in range(n_dets):
        (x, y, area, peak, fidx, ts, nx, ny, w, h, elong) = _DET.unpack_from(buf, off)
        off += _DET.size
        dets.append(Detection(x=x, y=y, area=area, peak=peak, frame_index=fidx,
                              timestamp=ts, nx=nx, ny=ny, width=w, height=h,
                              elongation=elong))
    rows = []
    for _ in range(n_rows):
        (code, rx, ry, rpk, rar, rw, rh, rel) = _REJ.unpack_from(buf, off)
        off += _REJ.size
        rows.append((REJECT_REASONS[code], rx, ry, rpk, rar, rw, rh, rel))

    return FrameResult(
        frame_index=frame_index,
        process_ms=process_ms,
        candidates=candidates,
        frame_peak=frame_peak,
        dim_peak=dim_peak,
        off_screen_peak=off_screen_peak,
        rejected_roi=rejected_roi,
        dim_pos=(dp0, dp1) if flags & FLAG_DIM_POS else None,
        amp_gate=(a0, a1, a2, a3, a4) if flags & FLAG_AMP_GATE else None,
        halo=(int(h0), h1, h2) if flags & FLAG_HALO else None,
        big_rejected=(int(b0), b1, b2, b3) if flags & FLAG_BIG_REJECTED else None,
        rejects={"area": c_area, "shape": c_shape, "dim": c_dim,
                 "roi": c_roi, "amp_area": c_amp, "halo": c_halo},
        detections=dets,
        rejected_blobs=rows,
    )
