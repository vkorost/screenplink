"""Arcade modes: the pluggable things to shoot at.

Importing this package registers the built-in modes, so anything that wants a
list of what is available only has to import `lsa.modes`.
"""

from .base import (Mode, ModeHost, ShotEvent, ShotOutcome, available, by_key,
                   by_name, register, registered)
from . import static as _static            # noqa: F401  (registers on import)
from .static import StaticTargets
from . import circles as _circles          # noqa: F401
from . import ball as _ball                # noqa: F401
from . import balls as _balls              # noqa: F401
from . import reaction as _reaction        # noqa: F401
# discriminate (shoot/no-shoot) was REMOVED on 2026-10-18 at his request --
# "I don't really understand what that is" -- and everything after it moved
# up a number. The module is gone from the package; its file is kept out of
# the import so nothing registers it.

# KEYS CORRECTED 2026-12-15. These comments said 7, 8, 9, A and had said so
# since the renumbering that followed the removal of shoot/no-shoot; the real
# keys are one lower and the menu tiles on disk had them right all along. A
# table keyed on digits lied here for three days once before.
# 6 AND 7 SWAPPED 2026-12-15 at his request, so the human figures run 7, 8, 9
# without a disc in the middle of them: "all the human-like targets are in
# contonous and uninterrupted row". The tile filenames carry the key glyph and
# were renamed in the same change -- a tile and a key that disagree is how a
# drill silently loses its picture.
from . import clay as _clay                # noqa: F401  (key 6)
from . import popup as _popup              # noqa: F401  (key 7, with 8 and 9
                                           #  the three human figures)
from . import image_target as _image       # noqa: F401  (RETIRED, no key:
                                           #  kept registered for its tests)
from . import advancing as _advancing      # noqa: F401  (key 8)
from . import animated as _animated        # noqa: F401  (key 9)
from . import menu as _menu                # noqa: F401  (key E; imported last, it lists the others)
from . import shortcuts as _shortcuts      # noqa: F401  (key K; after the menu, so M precedes K on its screen)

__all__ = ["Mode", "ModeHost", "ShotEvent", "ShotOutcome",
           "available", "by_key", "by_name", "register", "registered"]
