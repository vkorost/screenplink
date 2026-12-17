"""Is the camera actually delivering frames? One question, measured, no writes.

Exists for the repeatability gate, which has to decide between launches
whether the next one is worth running. It was deciding that by grepping the
app's log for stall messages, which is a guess about an instrument rather
than a measurement of it -- and it guessed wrong in both directions on
2026-10-15: it aborted a healthy sweep on a shutdown warning that turned out
to be survivable, and earlier it carried on through four launches against a
camera that was already dead.

A wedged Kiyo Pro needs a physical replug. Every launch after it stalls
measures the stall and not the app, so the gate must stop rather than spend
his monitor producing four copies of one failure.

Deliberately writes NO controls. Control traffic is the operation measured to
hang this camera; streaming is not. Opening and reading is safe, and it is
exactly the thing in question.

    python tools\\camera_alive.py [index]     exit 0 if alive, 1 if not
"""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

# Must be set before cv2 is imported: 73.8s -> 0.43s to open. See lsa/_env.py.
os.environ.setdefault("OPENCV_VIDEOIO_MSMF_ENABLE_HW_TRANSFORMS", "0")

import cv2  # noqa: E402

# A healthy open on this camera measures 0.4s; a wedged one has measured 5s,
# 7s and 40s. A healthy read returns 50+ frames in three seconds even on auto
# exposure in a dark room; a wedged one returns none at all.
OPEN_SECONDS_MAX = 20.0
FRAMES_MIN = 20
SECONDS = 3.0
# How far to look when no index is given. Four is plenty: this machine has
# shown a virtual camera at 0, the real one at 1 or 2, and phantoms above.
MAX_INDEX = 4


def configured_index(default: int = 2) -> int:
    """The camera index the APP will actually open, read from its settings.

    THE DEFAULT USED TO BE A BARE 2, and 2 is this camera's index on the
    machine this project was written on. On a second machine, 2026-12-14, the
    Kiyo Pro enumerated at 1 and index 2 was nothing at all -- so this check
    opened a device that does not exist, read zero frames, and reported the
    user's healthy camera as WEDGED. `run_live.ps1` then refused to launch,
    correctly, on a verdict about the wrong device, and a replug was asked for
    that nothing needed.

    That is RULES A11 -- identify a camera by what it DOES, never by name or
    index -- broken inside the guard written to protect the camera. The app
    itself has been obeying A11 since October; this tool was never revisited.
    It is also RULES C1: a check that cannot tell "absent" from "wedged"
    cannot fail the thing it checks, and "wedged" is the dangerous direction
    because it stops a launch that would have worked.

    So read the index the app is configured to use. An absent or unreadable
    settings file falls back to the old default, which keeps every existing
    caller behaving exactly as it did.
    """
    here = Path(__file__).resolve().parent
    for cfg in (here.parent / "config" / "settings.local.json",
                here.parent.parent / "config" / "settings.local.json"):
        try:
            raw = json.loads(cfg.read_text(encoding="utf-8"))
        except Exception:
            continue
        idx = raw.get("device_index")
        if isinstance(idx, int) and idx >= 0:
            return idx
    return default


def probe(index: int) -> tuple[bool, str]:
    """Open, read for a few seconds, release. No control writes, ever."""
    t = time.time()
    cap = cv2.VideoCapture(index, cv2.CAP_MSMF)
    opened = time.time() - t
    ok = bad = 0
    t = time.time()
    while time.time() - t < SECONDS:
        got, _frame = cap.read()
        if got:
            ok += 1
        else:
            bad += 1
    cap.release()
    fps = ok / SECONDS
    alive = ok >= FRAMES_MIN and opened <= OPEN_SECONDS_MAX
    return alive, (f"camera {index}: open {opened:.2f}s  frames {ok}  "
                   f"failures {bad}  {fps:.1f} fps  -> "
                   f"{'ALIVE' if alive else 'no frames'}")


def main() -> int:
    if len(sys.argv) > 1:
        index = int(sys.argv[1])
        alive, line = probe(index)
        print(line)
        if not alive:
            print("  it needs a physical replug; nothing in software "
                  "recovers it.")
        return 0 if alive else 1

    # NO INDEX GIVEN: find a camera by what it DOES, which is RULES A11 and
    # is why this tool stopped being trustworthy. It used to assume index 2 --
    # correct on the machine this was written on, nothing at all on the next
    # one -- and reported a healthy camera as WEDGED, which refused a launch
    # that would have worked. A replug also RE-ENUMERATES: 2026-12-14 left two
    # "Razer Kiyo Pro" device nodes and moved the working index, so even the
    # configured index is a hint rather than an answer.
    #
    # Reading is safe. A4 measured five minutes of pure streaming at 17,945
    # frames and zero failures; it is CONTROL WRITES that hang this camera,
    # and this tool performs none. So trying a few indices costs nothing the
    # camera minds, and answers the only question the launcher actually has:
    # is there a camera here that delivers frames.
    first = configured_index()
    order = [first] + [i for i in range(MAX_INDEX + 1) if i != first]
    for index in order:
        alive, line = probe(index)
        print(line)
        if alive:
            if index != first:
                print(f"  NOTE: the settings name camera {first}, but {index} "
                      f"is the one delivering frames. Windows has re-ordered "
                      f"them; the app identifies cameras by behaviour and "
                      f"will find it (RULES A11).")
            return 0
    print("  no camera at any index delivered frames. It needs a physical "
          "replug; nothing in software recovers it.")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
