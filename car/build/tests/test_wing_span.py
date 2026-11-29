"""T9.5.1 and T8.6.1 as the owner reads them (2026-11-29, docs/DECISIONS.md R13), on synthetic wings (right halves,
mm, y >= 0 out from the centre plane):
- rear: the wing's own supports do not break its span; any other part touching it or passing through it does;
- front: the span may be broken only in the middle (the nose or the wing's own supports, across the centre line),
  leaving two segments of >= 25.0 mm; a break anywhere else fails; unbroken, one piece of >= 50.0 mm.
"""
import numpy as np
import trimesh

import legality as L


def box(lo, hi):
    lo, hi = np.asarray(lo, float), np.asarray(hi, float)
    b = trimesh.creation.box(extents=hi - lo)
    b.apply_translation((lo + hi) / 2.0)
    return b


REAR = box((200.0, 0.0, 40.0), (215.0, 26.0, 42.5))        # 52 mm across the car
BODY = box((150.0, -20.0, 0.0), (214.0, 20.0, 30.0))


def test_rear_own_pylon_under_the_middle_does_not_break_it():
    span, breaks = L._rear_span([REAR], [BODY])                # the pylon is the wing's own: not a blocker
    assert abs(span - 52.0) < 0.3 and breaks == []


def test_rear_another_part_through_the_middle_breaks_it():
    halo_fin = box((205.0, 9.0, 30.0), (210.0, 11.0, 45.0))   # some other part through the wing at y 9-11
    span, breaks = L._rear_span([REAR], [BODY, halo_fin])
    assert span < 50.0 and breaks and 8.5 < breaks[0][0] < 9.5
    centre_fin = box((205.0, 0.0, 30.0), (210.0, 1.0, 45.0))   # one through the centre: 2 x 25 left, not 50 unbroken
    span, _ = L._rear_span([REAR], [BODY, centre_fin])
    assert span < 50.0


FRONT = box((20.0, 0.0, 6.0), (35.0, 36.5, 8.5))            # one piece, 73 mm across


def test_front_unbroken_is_one_piece():
    r = L._front_span([FRONT], [])
    assert r["pass"] and "one piece" in r["note"] and abs(r["margin"] - 23.0) < 0.3


def test_front_central_break_two_segments():
    nose = box((10.0, 0.0, 0.0), (40.0, 6.0, 20.0))           # through the middle, 12 mm wide across the car
    r = L._front_span([FRONT], [nose])
    assert r["pass"] and "two segments" in r["note"] and abs(r["margin"] - (36.5 - 6.0 - 25.0)) < 0.3


def test_front_central_break_too_wide_fails():
    nose = box((10.0, 0.0, 0.0), (40.0, 12.5, 20.0))
    assert not L._front_span([FRONT], [nose])["pass"]


def test_front_off_centre_support_fails_even_with_long_segments():
    nose = box((10.0, 0.0, 0.0), (40.0, 3.0, 20.0))
    pylon = box((24.0, 5.0, 0.0), (30.0, 6.5, 6.2))           # the wing's own support, off the centre, touching it
    r = L._front_span([FRONT], [nose, pylon])
    assert not r["pass"] and "off the centre" in r["note"]


def test_front_split_halves_with_supports_at_their_inner_ends():
    half = box((20.0, 8.0, 6.0), (35.0, 36.5, 8.5))           # halves from y 8 (the team car's two-piece wing)
    strut = box((22.0, 7.0, 6.0), (33.0, 9.6, 8.5))           # leaves through the inner end, flaring onto the wing
    r = L._front_span([half], [strut])
    assert r["pass"] and abs(r["margin"] - (36.5 - 9.6 - 25.0)) < 0.3
