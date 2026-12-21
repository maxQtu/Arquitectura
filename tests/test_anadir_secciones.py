# SPDX-License-Identifier: GPL-3.0-or-later
from arquitectura.automatic_views_2d import SectionSpec, ViewOptions, merge_options


def _spec(label, y=0.):
    return SectionSpec(label, (0., y), (10., y), 1)


def test_adding_section_keeps_existing_views():
    existing = ViewOptions(('Norte', 'Sur'), (_spec('A-A'),), ('SE',), graphic=False, levels=False)
    new = ViewOptions((), (_spec('B-B', 5.),), ())
    merged = merge_options(existing, new)
    assert merged.elevations == ('Norte', 'Sur')
    assert merged.isometrics == ('SE',)
    assert [s.label for s in merged.sections] == ['A-A', 'B-B']
    # Presentation of the existing file is preserved.
    assert merged.graphic is False and merged.levels is False


def test_same_name_section_replaced_in_place():
    existing = ViewOptions((), (_spec('A-A'), _spec('B-B', 5.)), ())
    new = ViewOptions((), (_spec('a-a', 9.),), ())
    merged = merge_options(existing, new)
    assert [s.label for s in merged.sections] == ['a-a', 'B-B']
    assert merged.sections[0].a == (0., 9.)


def test_elevations_and_isometrics_unioned_in_canonical_order():
    existing = ViewOptions(('Sur',), (), ('SE',))
    new = ViewOptions(('Norte',), (), ('NE',))
    merged = merge_options(existing, new)
    assert merged.elevations == ('Norte', 'Sur')
    assert merged.isometrics == ('NE', 'SE')
