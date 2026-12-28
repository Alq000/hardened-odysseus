"""The replaced character is blended back without a halo (ground-truth synthetic shot, see halo_bench.py)."""
import os, sys

import pytest

sys.path.insert(0, os.path.dirname(__file__))
pytest.importorskip("av")
pytest.importorskip("cv2")
import halo_bench as hb  # noqa: E402

TOOL = os.path.join(os.path.dirname(__file__), "..", "files", "h3vid_tool.py")


@pytest.fixture(scope="module")
def shot(tmp_path_factory):
    d = str(tmp_path_factory.mktemp("halo"))
    return d, hb.load_tool(TOOL), hb.scene(os.path.join(d, "scene"), 3, 20)


def test_soft_edge_has_no_render_background_fringe(shot):
    d, tool, sc = shot
    r, _ = hb.run_case(tool, sc, os.path.join(d, "matte"), sc["alpha"], sc["plate"])
    assert r["halo%"] < 5, r          # before the fix: ~29 % of edge+ring pixels visibly off
    assert r["inner"] < 0.1, r        # the character's own pixels stay as rendered


def test_redrawn_background_drift_does_not_show(shot):
    d, tool, sc = shot
    r, _ = hb.run_case(tool, sc, os.path.join(d, "nomatte"), [], sc["plate"])
    assert r["ring"] < 1.0, r         # before: ~3 levels of the render's drift around the character
    assert r["halo%"] < 6, r


def test_switches_restore_old_blend(shot):
    d, tool, sc = shot
    r, _ = hb.run_case(tool, sc, os.path.join(d, "off"), sc["alpha"], sc["plate"], {"match": False, "unmix": False})
    assert r["halo%"] > 15, r         # the bench really detects the halo
