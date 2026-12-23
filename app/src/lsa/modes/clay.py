"""Clay Pigeon: one bird on a thrown arc, broken or not broken.

Asked for 2026-12-15, in his own words and from his own trap field: *"a disk
(similar to what a clay pigeon target looks like) will move from either right
to left or left to right... the clay pigeon should be moving from either the
left or right side. Or from the bottom left or bottom right corner. And maybe
one time out of, let's say, five times, it will be moving from bottom left to
bottom right, or vice versa. Basically, I'm describing my experience shooting
clay pigeons myself."*

It REPLACES Static Target on key 7, at his instruction: Static Target and
Moving Target are the same figures standing still and walking, and one of them
was enough. `image_target.py` is left on disk and simply not imported by the
package, the way `discriminate` was retired in October -- a drill that is gone
from the menu but whose code can be read, rather than a deletion.

WHAT IS TRUE OF A REAL BIRD, AND IS MODELLED HERE
-------------------------------------------------
* It is THROWN, so it flies a parabola: fast and rising on the way out, slower
  and falling at the far end. A target moving at a constant speed in a straight
  line is the Moving Target drill, which already exists.
* It comes from a trap at one side or one corner, never from the middle.
* Most birds cross. Now and then the trap throws a low one that skims, which is
  the shot everybody misses, and that is his one-in-five.
* You get one shot at it in the sense that matters: miss, and it is gone off
  the far side. Nothing punishes the miss except the bird you did not break.

FIVE PATTERNS, AND WHY THE ARC IS DERIVED RATHER THAN TYPED
-----------------------------------------------------------
A pattern says only where the bird enters, where it leaves, and how high it
peaks, all as fractions of the playfield. The velocity and the gravity are
then SOLVED for the crossing time, so changing the speed multiplier or running
on a different panel cannot produce an arc that leaves the screen or one that
barely moves:

    vx = (x1 - x0) / T
    g  = 8 * (y0 - apex) / T^2        peak at T/2
    vy = -g * T / 2                   so it returns to y0 at T

That also makes the rewind exact. `Mode.shot_age` says how old a detection is,
and a parabola can be evaluated at any time, so `_position_at` asks where the
bird WAS rather than approximating it. The ball drill has to unfold bounces to
do the same thing; this one does not.

SPEED IS IN SCREEN WIDTHS A SECOND, never pixels, and capped at
`LASER_SPEED_CEILING` for the reason measured there: a target crossing faster
than about two screen widths a second moves more than its own width inside one
100 ms laser pulse, and the detector reports a streak instead of a dot.

BRIGHTNESS. The bird is a dark fill with a bright outline, the same shape of
decision as the ball: the fill is what a dot LANDS ON, and the detector scores
`red - max(green, blue)`, so every unit of grey under the dot comes off its
score. The ball's note records a fill that cost 55 units and took his median
shot from 85 to 30. Everything here is red excess 0 and comes from the palette
in `display/layers.py`; a literal grey in a drill is a RULES B10 violation and
`tests/test_ceiling.py` renders every registered drill to catch one.
"""

from __future__ import annotations

import math
import random

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPen

from ..display.layers import (GREY_HI, GREY_MISS as COOL, GREY_HIT as GOOD,
                              grey_at, mono)
from ..display.scene import RenderContext
from ..audio.mixer import CLAY_BREAK_SOUND, CLAY_LAUNCH_SOUND
from .. import ghost
from .base import LASER_SPEED_CEILING, Mode, ShotEvent, ShotOutcome, register

OUTLINE = QColor(GREY_HI)          # red excess 0, under the artwork ceiling
# As dark as the ball's fill, and for the identical reason: 20 against a
# background of 10 costs a landing dot ten units of score, which his dimmest
# logged shot (31) can afford. See the module docstring.
FILL = grey_at(0.25)
# The rim line inside the dome, which is what makes it read as a clay rather
# than a coin. Dimmer than the outline so it cannot be mistaken for the edge.
RIM = grey_at(0.55)


# (label, x0, y0, x1, apex, weight) in playfield fractions. y grows DOWNWARD,
# so a smaller apex is higher. Weights are his: the low skimming bird is one
# throw in five, the four ordinary ones share the rest.
PATTERNS = (
    ("left",       0.00, 0.72, 1.00, 0.26, 0.20),
    ("right",      1.00, 0.72, 0.00, 0.26, 0.20),
    ("low left",   0.00, 0.97, 1.00, 0.30, 0.20),
    ("low right",  1.00, 0.97, 0.00, 0.30, 0.20),
    ("skimmer",    0.00, 0.93, 1.00, 0.74, 0.10),
    ("skimmer R",  1.00, 0.93, 0.00, 0.74, 0.10),
)


@register(key=Qt.Key_6)
class ClayPigeon(Mode):
    """One clay on a thrown arc. Break it before it reaches the far side."""

    # a broken clay is gone, so there is nothing left to mark. A MISS
    # still leaves its hole. See `Mode.hit_leaves_a_hole`.
    hit_leaves_a_hole = False

    name = "clay"
    title = "Clay Pigeon"
    versus_ready = True
    summary = "One bird, thrown on an arc. Every break throws the next one faster."
    animated = True
    supports_speed = True

    # A missed bird leaves the screen and the next is thrown after a pause, so
    # there ARE intervals with nothing to shoot. The ball drill can leave this
    # False because it respawns inside the very `shot()` that scored; this one
    # cannot, and `note_target` records each bird's life so the ghost scorer
    # does not count the dead air against him.
    ghost_has_waits = True

    START_SPEED = 0.34        # screen widths a second, crossing speed
    SPEED_STEP = 1.05         # +5% per break, as the ball escalates
    MAX_LEVEL = 5
    # OF THE SHORT SIDE, and his call: "the bird size should be something
    # similar to the escalating ball, maybe just a bit smaller". The ball is
    # 0.07, so this is 0.065 -- a bit smaller, and well clear of the size he
    # once reported unhittable. He can change the flight speed himself with
    # Page Up and Page Down; the size is not his to change, which is why it
    # is set where he asked rather than where it looked best to me.
    RADIUS_FRAC = 0.065

    # HOW FLAT THE DISC IS DRAWN, and it is tied to the hit test below.
    #
    # The bird is TESTED as a circle of `ring_hit_radius(r)`, exactly as the
    # ball is. Drawing it very flat while testing a circle would score hits on
    # empty screen above and below it -- the shooter would see a miss break
    # the bird, which is the same family of complaint as one shot taking two
    # balls. So the drawn shape is kept near enough to the tested one that the
    # difference is not visible from the firing line: at 0.58 the disc's
    # height is a little over half its width, which still reads as a clay seen
    # at an angle rather than a coin face-on.
    #
    # If this is ever flattened further, the hit test has to become elliptical
    # in the same change.
    SQUASH = 0.58
    # THE TRAP RESET, AND IT IS RANDOM. Asked for 2026-12-16: "there must be a
    # random interval of anywhere from 0.5 seconds to 1.5 seconds between the
    # first Clay Pigeon either shot or disappearing and the next Clay Pigeon
    # launching."
    #
    # It was a flat 0.55 s. A fixed gap is trained against within a few
    # repetitions and then the drill measures counting rather than shooting --
    # the same reasoning already written into the Reaction drill's own
    # MIN_WAIT/MAX_WAIT, and the reason that one is random too.
    #
    # The floor is still long enough to SEE that a bird got away, which is
    # what the old comment on 0.55 was protecting: a trap that reloaded
    # instantly makes a miss look like a bird that was never thrown.
    # RAISED BY A SECOND, 2026-12-16, after he shot it: "the clay pidgen
    # launches as soon as the other one disappears ... lets increase the
    # delay by 1 second." The band was 0.5 to 1.5 and it was live; what made
    # it feel instant is that BREAK_S of it is spent showing the fragments,
    # so on a short draw the empty screen lasted about a twentieth of a
    # second. The gap he perceives is the draw MINUS the break animation.
    RELOAD_MIN_S = 1.5
    RELOAD_MAX_S = 2.5

    # THE TRAP IS HEARD BEFORE THE BIRD IS SEEN. Asked for 2026-12-16 after
    # he shot it: "what is happening now is that Clay Pigeon appears, and
    # then the sound plays. I need to hear the sound first and then see the
    # Clay Pidgeon fly into my view. Then it would look more realistic."
    #
    # That is how a real trap reads: the thump reaches you before the clay
    # clears the house. The sound is 0.86 s long, so it is still running as
    # the bird comes out, which is also right.
    #
    # It is taken OUT of the reset, not added to it: the throw still lands
    # between RELOAD_MIN_S and RELOAD_MAX_S after the last bird died, and
    # the cue simply goes out this much earlier. Adding it would quietly
    # stretch a band he has already set twice.
    LAUNCH_LEAD_S = 0.30

    # AND THE ROUND DOES NOT START WITH A BIRD IN YOUR FACE. Asked for
    # 2026-12-16: "when I start the clay pidgeon level, wait at least 2
    # seconds before you launch the first clay pidgeon in the level."
    #
    # Separate from the reload band on purpose. The reload is the rhythm of
    # the drill once it is running; this is the moment you press 6, look up
    # and get the gun into your shoulder. A trap does not throw while you
    # are still walking to the stand.
    FIRST_THROW_S = 2.0
    BREAK_S = 0.45            # how long the fragments live

    def _reload_s(self) -> float:
        """How long the trap waits before the next throw. ONE definition.

        Drawn from the drill's own stream so a seeded test is repeatable, and
        drawn HERE rather than in `_throw`, so the first bird of a round is
        unaffected: at `start()` nothing has been reloaded yet, and the
        pattern pick is still the first draw of the round. `test_mode_speed`
        seeds this drill and reads the first throw's arc.
        """
        return self._rng.uniform(self.RELOAD_MIN_S, self.RELOAD_MAX_S)

    def ghost_ceiling(self):
        return ghost.escalating_ceiling(self.MAX_LEVEL)

    def moving_at(self, t: float) -> bool:
        """In flight for the whole round, so the sensitivity learner pauses."""
        return True

    def __init__(self) -> None:
        self.visible = True
        self._rng = random.Random()
        self.level = 1
        self.best_level = 1
        self.shots = 0
        self.hits = 0
        self.thrown = 0
        self.missed = 0
        # flight
        self.pattern = PATTERNS[0][0]
        self.x = self.y = 0.0
        self.x0 = self.y0 = 0.0
        self.vx = self.vy = 0.0
        self.g = 0.0
        self.t_launch = -99.0
        self.duration = 1.0
        self.alive = False
        self.r = 10.0
        self.next_at = 0.0
        # When the trap is HEARD, and whether it has been. Real attributes
        # rather than something derived on the fly: a drill built directly
        # by a test must behave the same as one the host built.
        self.sound_at = 0.0
        self._launch_cued = True
        # the break
        self.break_at = -99.0
        self.break_pos = (0.0, 0.0)
        self.break_seed = 0

    # -- lifecycle ------------------------------------------------------------

    def start(self, ctx: RenderContext) -> None:
        self.level = 1
        self.best_level = 1
        self.shots = 0
        self.hits = 0
        self.thrown = 0
        self.missed = 0
        self.alive = False
        self.break_at = -99.0
        self.reset_targets()
        self._schedule_throw(ctx, first=True)

    def _speed_frac(self) -> float:
        """Crossing speed in screen widths a second, at his multiplier."""
        return min(LASER_SPEED_CEILING,
                   self.START_SPEED
                   * (self.SPEED_STEP ** (min(self.level, self.MAX_LEVEL) - 1))
                   * self.speed_scale)

    def _schedule_throw(self, ctx: RenderContext, first: bool = False) -> None:
        """Set when the trap is heard and when the bird comes out.

        ONE definition, used by the round's first bird and by every reload,
        so the shooter hears the same thing every time. The radius is set
        here too: a bird's size is a property of the PLAYFIELD, not of a
        particular throw, and setting it here means a drill that has not
        thrown yet still reports the size it will use.
        """
        field = self.playfield(ctx)
        self.r = self.RADIUS_FRAC * self.target_span(field)
        gap = self.FIRST_THROW_S if first else self._reload_s()
        self.next_at = ctx.now + gap
        self.sound_at = self.next_at - self.LAUNCH_LEAD_S
        self._launch_cued = False

    def _pick(self) -> tuple:
        """One pattern, by weight. His one-in-five is the two skimmers."""
        total = sum(p[5] for p in PATTERNS)
        u = self._rng.random() * total
        for p in PATTERNS:
            u -= p[5]
            if u <= 0.0:
                return p
        return PATTERNS[0]                              # pragma: no cover

    #: How far a throw may differ from its pattern, as a fraction of the
    #: playfield's height. His instruction, 2026-12-20: "I need you to make
    #: sure that the pigeon flies differently each time ... the height
    #: trajectory should not be exactly the same. It should be slightly
    #: different at random intervals."
    #:
    #: A pattern is a FAMILY now rather than one arc. The table still says
    #: which corner the bird comes from and roughly how high it goes; the
    #: throw draws its own apex and launch height inside these bounds, so two
    #: "left" birds never fly the same line.
    APEX_JITTER = 0.06          # +/- this on the peak
    LAUNCH_JITTER = 0.025       # +/- this on where it leaves the trap
    #: The arc may never peak above this fraction from the top of the
    #: playfield. The playfield already excludes the scoreline, so this is
    #: headroom inside it and nothing to do with the window.
    APEX_CEILING = 0.10
    #: And it must still RISE by at least this much, or a jittered skimmer
    #: could come out flat and stop being a thrown bird at all.
    MIN_RISE = 0.12

    def _throw(self, ctx: RenderContext) -> None:
        field = self.playfield(ctx)
        self.r = self.RADIUS_FRAC * self.target_span(field)
        label, fx0, fy0, fx1, fapex, _w = self._pick()
        self.pattern = label

        # EVERY THROW IS ITS OWN ARC. Drawn from the drill's own RNG, so a
        # seeded test still replays exactly, and CLAMPED so the guarantee the
        # solver was written for survives: no jittered value can put a bird
        # off the playfield or flatten it into a slide.
        fy0 = min(0.99, max(0.55,
                            fy0 + self._rng.uniform(-self.LAUNCH_JITTER,
                                                    self.LAUNCH_JITTER)))
        fapex = fapex + self._rng.uniform(-self.APEX_JITTER, self.APEX_JITTER)
        fapex = max(self.APEX_CEILING, min(fapex, fy0 - self.MIN_RISE))

        self.x0 = field.left() + fx0 * field.width()
        self.y0 = field.top() + fy0 * field.height()
        x1 = field.left() + fx1 * field.width()
        apex = field.top() + fapex * field.height()

        span = abs(x1 - self.x0)
        speed_px = self._speed_frac() * field.width()
        self.duration = max(0.35, span / max(speed_px, 1e-6))
        t = self.duration
        self.vx = (x1 - self.x0) / t
        # Peak at the halfway point, back to the launch height at the far side.
        self.g = 8.0 * (self.y0 - apex) / (t * t)
        self.vy = -self.g * t * 0.5

        self.t_launch = ctx.now
        self.alive = True
        self.thrown += 1
        self.x, self.y = self.x0, self.y0
        # THE ONE EVENT THIS DRILL IS BUILT AROUND, written down. `t_launch`
        # is on `perf_counter`, the clock `ShotEvent.t` and a recording's
        # `t_start_perf` share, so a camera frame can be tied to the bird that
        # produced it -- which is how the display's own delay is measured with
        # no gun in the room (see `Mode.take_note`).
        self._queued_note = (
            f"clay: bird {self.thrown} thrown at t={self.t_launch:.4f} from "
            f"({self.x0:.0f},{self.y0:.0f}), {self.pattern}, r={self.r:.0f}px, "
            f"{(self.vx * self.vx + self.vy * self.vy) ** 0.5:.0f}px/s, "
            f"{self.duration:.2f}s in the air")
        # The sound is NOT made here. It goes out `LAUNCH_LEAD_S` earlier,
        # from `advance`, so the trap is heard before the bird is seen.

    def respeed(self, ctx: RenderContext) -> None:
        """Page Up / Page Down mid-round.

        The bird in the air keeps its arc: re-solving it would teleport a
        target somebody is tracking. The new speed applies to the next throw,
        which is what a trap would do anyway.
        """
        return

    # -- play -----------------------------------------------------------------

    def _at(self, dt: float) -> tuple[float, float]:
        """Where the bird is `dt` seconds after it left the trap."""
        return (self.x0 + self.vx * dt,
                self.y0 + self.vy * dt + 0.5 * self.g * dt * dt)

    def _position_at(self, age: float, ctx: RenderContext) -> tuple[float, float]:
        """Where it was `age` seconds ago. Exact: a parabola has a closed form,
        so unlike the bouncing drills nothing has to be unfolded."""
        return self._at(max(0.0, (ctx.now - age) - self.t_launch))

    def begin_now(self, ctx) -> None:
        """Throw the opening bird immediately. See `Mode.begin_now`.

        The round normally waits `FIRST_THROW_S` -- two seconds, asked for on
        2026-12-16 -- so there is nothing in the air when a walk-through
        looks. The trap cue is brought forward with it, so no sound is left
        queued behind a bird that has already been thrown.
        """
        self.next_at = 0.0
        self.sound_at = 0.0

    def advance(self, ctx: RenderContext) -> bool:
        if self.alive:
            dt = ctx.now - self.t_launch
            self.x, self.y = self._at(dt)
            if dt >= self.duration:
                # Gone off the far side, unbroken.
                self.alive = False
                self.missed += 1
                self.note_target(self.t_launch, ctx.now)
                self._schedule_throw(ctx)
        else:
            if not self._launch_cued and ctx.now >= self.sound_at:
                # THE TRAP, HEARD FIRST. Queued rather than returned: a
                # throw is not a consequence of a trigger pull, so it does
                # not ride home on `ShotOutcome.sound`. In two players both
                # halves cue in the same tick and the host collapses
                # identical cues, so one trap is heard rather than two.
                self._queued_sound = CLAY_LAUNCH_SOUND
                self._launch_cued = True
            if ctx.now >= self.next_at:
                self._throw(ctx)
        return True

    def shot(self, ev: ShotEvent, ctx: RenderContext) -> ShotOutcome:
        self.shots += 1
        if not self.alive:
            return ShotOutcome.miss()
        off, bx, by = self._best_hit(ev, ctx)
        if off > 1.0:
            return ShotOutcome.miss()

        self.hits += 1
        reached = self.level
        self.level = min(self.MAX_LEVEL, self.level + 1)
        self.best_level = max(self.best_level, self.level)
        self.alive = False
        self.note_target(self.t_launch, ev.t)
        self.break_at = ev.t
        self.break_pos = (bx, by)
        self.break_seed = self._rng.randrange(1 << 30)
        self._schedule_throw(ctx)
        return ShotOutcome(hit=True, points=reached, target_id="clay",
                           sound=CLAY_BREAK_SOUND)

    def _hit_frame(self, age: float) -> tuple:
        """The bird's hit ellipse: (half-along, half-across, tilt in radians).

        THE SAME NUMBERS `_dome` DRAWS WITH, which is the whole point. The
        bird is drawn as an ellipse of `r` by `r * SQUASH`, tilted along its
        heading; it was TESTED as a circle of `r`. At his bird radius of
        118px that is a drawn half-height of 68px against a tested radius of
        121px -- a band of about 50px of empty screen above and below the
        clay that scored a hit, which is what he reported on 2026-12-16:
        "the red dot clearly lands in front of the target and the target
        registers hit; that's counterintuitive".

        `test_modes` 22d already said this had to happen: "If the disc is
        ever flattened further, the hit test has to become elliptical in the
        SAME change". It was flattened at birth and the test never followed.
        """
        half = self.ring_stroke(self.r) / 2.0
        vy = self.vy + self.g * max(0.0, age)
        return (self.r + half,
                self.r * self.SQUASH + half,
                math.atan2(vy, self.vx) * 0.35)

    #: Half a camera frame at 45fps, added to each end of the pulse. The
    #: detector sees the laser on the frames it was EXPOSED for, so the real
    #: pulse began a little before the first of them and ended a little after
    #: the last. Deliberately small: the span itself does the work.
    PULSE_EDGE_S = 0.011

    def _hit_span(self, ev: ShotEvent, ctx: RenderContext) -> tuple:
        """The ages to test, earliest and latest, for the whole laser pulse.

        THE SHOT IS NOT AN INSTANT. The laser is lit for 40 to 50ms and the
        detector reports both ends: `ev.t` is the first frame it was seen on
        and `ev.t_end` the last. Testing one instant throws that away, and at
        2100px/s the bird travels about 95px during the pulse -- comparable
        to its own radius.

        Reported by him on 2026-12-16 after a recorded session: shots whose
        dot was plainly inside the bird in the camera frame were scored
        misses. Measured from that footage, the app's tested position sat a
        median of 11 camera pixels from where the camera actually saw the
        bird, with a spread of -31 to +26 and NO bias -- about two frames of
        jitter between the app painting the bird and the camera exposing it.
        A lag correction cannot remove scatter; covering the span can,
        because the span is where the uncertainty already lives.

        His rule, which this implements: "if the red dot lands inside the
        outline - that's a hit; because the red dot is equivalent of the
        bullet hitting that target."
        """
        t_end = ev.t if ev.t_end is None else max(ev.t, ev.t_end)

        # READ THE LAG, DO NOT SUBTRACT IT OUT OF A CLAMPED NUMBER.
        #
        # This used to say `lag = self.shot_age(ev, ctx) - (ctx.now - ev.t)`,
        # which is the right arithmetic against an UNCLAMPED age and wrong
        # against the real one: `shot_age` clamps at `MAX_REWIND_S`, so once
        # the pulse is long enough to reach that ceiling the subtraction
        # returns a lag far smaller than the real one -- and silently, since
        # every number involved stays plausible.
        #
        # MEASURED 2026-12-20, from his own round: his pulses ran a median of
        # 122 ms with a p90 of 189 and a maximum of 247, against the 59 ms
        # median this app was built on. TEN of 106 shots were long enough to
        # hit the ceiling, so ten of them had their whole test span computed
        # from a lag that was never set.
        lag = max(0.0, float(getattr(ctx, "shot_pipeline_lag_s", 0.0) or 0.0))

        # Clamped as one span rather than two independent ends, so a long
        # pulse cannot invert it: the oldest end is what the ceiling exists
        # to bound, and the newest end must never overtake it.
        age_oldest = min(self.MAX_REWIND_S,
                         (ctx.now - ev.t) + lag + self.PULSE_EDGE_S)
        age_newest = (ctx.now - t_end) + lag - self.PULSE_EDGE_S
        age_newest = max(0.0, min(age_newest, age_oldest))
        return age_newest, max(0.0, age_oldest)

    def _best_hit(self, ev: ShotEvent, ctx: RenderContext) -> tuple:
        """`(offset, x, y)` for the instant of the pulse that came closest.

        Samples the span rather than its ends only: the bird travels an arc,
        so the closest approach can be in the middle of the pulse.
        """
        lo, hi = self._hit_span(ev, ctx)
        best = None
        steps = 9
        for i in range(steps):
            age = lo + (hi - lo) * (i / (steps - 1.0)) if steps > 1 else lo
            bx, by = self._position_at(age, ctx)
            off = self._hit_offset(ev, bx, by, age)
            if best is None or off < best[0]:
                best = (off, bx, by)
        return best

    def _hit_offset(self, ev: ShotEvent, bx: float, by: float,
                    age: float) -> float:
        """How far outside the bird the shot landed, as a FRACTION.

        <= 1.0 is a hit. Returned as a fraction rather than pixels so one
        number covers both axes of an ellipse; `nearest` scales it back into
        pixels for reporting.
        """
        a, b, tilt = self._hit_frame(age)
        dx, dy = ev.x - bx, ev.y - by
        cos, sin = math.cos(-tilt), math.sin(-tilt)
        along = dx * cos - dy * sin
        across = dx * sin + dy * cos
        return math.hypot(along / max(a, 1e-6), across / max(b, 1e-6))

    def nearest(self, ev: ShotEvent, ctx: RenderContext):
        if not self.alive:
            return None
        # The SAME span the hit test uses, so "32px outside" describes the
        # instant that actually decided it rather than a different one.
        frac, bx, by = self._best_hit(ev, ctx)
        reach = math.hypot(ev.x - bx, ev.y - by) / max(frac, 1e-6)
        return ("clay", math.hypot(ev.x - bx, ev.y - by), reach)

    def aim_debug(self, ev: ShotEvent, ctx: RenderContext) -> "str | None":
        """The shared aim line, plus DRAWN against TESTED for this bird.

        THE MEASUREMENT THAT SEPARATES TWO EXPLANATIONS, added 2026-12-16
        after he reported "sometimes I see the red dots ending up on the
        target but it doesn't register the hit".

        The log already said where the shot landed relative to the position
        the app TESTED. It never said where the bird was DRAWN at that
        moment, so there was no way to tell a model error from a shooter
        leading a fast bird -- and the along-track bias measured that
        evening reversed sign with speed, which is what each explanation
        predicts in opposite directions.

        `on_drawn` is the number that settles it: the shot measured against
        the bird HE COULD SEE, in the same ellipse units the hit test uses.
        At or under 1.0 it was on the bird. So:

            on_drawn <= 1 and the shot MISSED  -> the app is wrong
            on_drawn >  1 and he thought he hit -> he was leading it

        Pure reporting. It changes no decision and no score.
        """
        base = super().aim_debug(ev, ctx)
        if base is None or not self.alive:
            return base
        age = self.shot_age(ev, ctx)
        tx, ty = self._position_at(age, ctx)
        on_tested = self._hit_offset(ev, tx, ty, age)
        on_drawn = self._hit_offset(ev, self.x, self.y, 0.0)
        gap = math.hypot(self.x - tx, self.y - ty)
        return (f"{base} [model: drawn=({self.x:.0f},{self.y:.0f}) "
                f"tested=({tx:.0f},{ty:.0f}) rewound {gap:.0f}px; "
                f"shot=({ev.x:.0f},{ev.y:.0f}) on_tested={on_tested:.2f} "
                f"on_drawn={on_drawn:.2f}]")

    def aim_measure(self, ev: ShotEvent, ctx: RenderContext):
        if not self.alive:
            return None
        bx, by = self._position_at(self.shot_age(ev, ctx), ctx)
        # The bird's own heading at that instant, not its launch heading: the
        # along/cross split is only meaningful against the direction it is
        # actually travelling, and on a parabola that changes the whole way.
        dt = max(0.0, (ctx.now - self.shot_age(ev, ctx)) - self.t_launch)
        return self.aim_offsets(ev, bx, by, self.vx, self.vy + self.g * dt)

    def aim_point(self, ctx: RenderContext):
        """Where a test should shoot to hit it. None while the trap resets."""
        return (self.x, self.y) if self.alive else None

    def status(self) -> str:
        mult = self.SPEED_STEP ** (self.level - 1)
        top = "  (top)" if self.level >= self.MAX_LEVEL else ""
        return (f"level {self.level}/{self.MAX_LEVEL}{top}   speed x{mult:.2f}   "
                f"{self.hits}/{self.thrown} broken   best level {self.best_level}")

    # -- drawing --------------------------------------------------------------

    def occluders(self, ctx: RenderContext):
        """Solid, so bullet holes do not show through it. One shared definition
        in `base`, so this and the ball cannot drift apart."""
        if ctx.calibrating or not self.alive:
            return []
        return [self.disc_occluder(self.z, self.x, self.y, self.r)]

    def _dome(self, p: QPainter, cx: float, cy: float, r: float) -> None:
        """A clay in flight: a squashed ellipse with a rim, tilted along the
        line it is travelling, so it reads as a thrown disc seen edge-on
        rather than a ball."""
        squash = self.SQUASH                # tied to the hit test: see SQUASH
        p.save()
        p.translate(cx, cy)
        p.rotate(math.degrees(math.atan2(self.vy, self.vx)) * 0.35)
        p.setBrush(FILL)
        p.setPen(QPen(OUTLINE, self.ring_stroke(r)))
        p.drawEllipse(QPointF(0.0, 0.0), r, r * squash)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(RIM, max(1.0, self.ring_stroke(r) * 0.7)))
        p.drawEllipse(QPointF(0.0, 0.0), r * 0.58, r * squash * 0.58)
        p.restore()

    def _fragments(self, p: QPainter, ctx: RenderContext) -> None:
        age = ctx.now - self.break_at
        if age >= self.BREAK_S:
            return
        k = age / self.BREAK_S
        c = QColor(GOOD)
        c.setAlphaF(max(0.0, 1.0 - k))
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(c, max(2.0, self.r * 0.14)))
        cx, cy = self.break_pos
        rng = random.Random(self.break_seed)
        reach = self.r * (0.6 + k * 2.6)
        for _ in range(9):
            a = rng.random() * math.tau
            spread = 0.55 + rng.random() * 0.9
            x1 = cx + math.cos(a) * reach * spread
            y1 = cy + math.sin(a) * reach * spread
            x2 = cx + math.cos(a) * reach * spread * 1.35
            y2 = cy + math.sin(a) * reach * spread * 1.35
            p.drawLine(QPointF(x1, y1), QPointF(x2, y2))

    def paint(self, p: QPainter, ctx: RenderContext) -> None:
        p.setRenderHint(QPainter.Antialiasing)
        if self.alive:
            self._dome(p, self.x, self.y, self.r)
        self._fragments(p, ctx)

        p.setFont(mono(max(14, ctx.height // 52), bold=True))
        p.setPen(COOL)
        box = QRectF(ctx.rect).adjusted(0, ctx.height * 0.04, 0, 0)
        p.drawText(box, Qt.AlignHCenter | Qt.AlignTop,
                   f"LEVEL {self.level}" +
                   (" (MAX)" if self.level >= self.MAX_LEVEL else ""))
