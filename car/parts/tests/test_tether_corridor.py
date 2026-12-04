"""T6.1 (owner O12): the tether line runs the car's whole length through the two guides. Part 1's corridor
(geometry_contract) must hold the line the parts' guides set (component_contract), and the referee's 2 mm
bundle (y +-1, z +-1 about the line) must lie inside it; the block's underside slot must contain it too."""
import component_contract as cc
import geometry_contract as gc


def test_the_corridor_holds_the_line_the_guides_set():
    line_z = cc.TETHER_GUIDE_BOTTOM_Z + cc.TETHER_GUIDE_OD / 2.0
    assert abs(line_z - gc.TETHER_LINE_Z_MM) < 1e-9
    assert gc.TETHER_CORRIDOR_TOP_Z_MM >= line_z + 1.0 + 0.2          # the bundle's top, with margin
    assert gc.TETHER_CORRIDOR_HALF_Y_MM >= 1.0 + 0.2                  # the bundle's side rays, with margin


def test_the_block_slot_contains_the_corridor():
    assert gc.MODEL_BLOCK_SLOT_WIDTH_MM / 2.0 >= gc.TETHER_CORRIDOR_HALF_Y_MM
    assert gc.MODEL_BLOCK_SLOT_TOP_Z_MM >= gc.TETHER_CORRIDOR_TOP_Z_MM
