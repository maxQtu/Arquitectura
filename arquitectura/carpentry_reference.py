# SPDX-License-Identifier: GPL-3.0-or-later
"""Four longitudinal placement states shared by all straight carpentry tools.

The local x coordinate follows the wall axis; reflection is perpendicular to
it, not a change of facade. The original three station values remain valid.
"""

LABELS = {1: 'Jamba inicial', 2: 'Jamba opuesta simetrica',
          0: 'Centro', 3: 'Centro simetrico'}


def next_reference(mode):
    return {1: 2, 2: 0, 0: 3, 3: 1}[mode]


def reflected_hand(hand):
    return 'right' if hand == 'left' else 'left'


def reference_hand(mode, original='left'):
    return reflected_hand(original) if mode in (2, 3) else original
