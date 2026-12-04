"""Screenshot geometry: the grid we recover must not depend on zoom or pan."""
import math

import pytest

from app import gamedata, vision
from app.schemas import Calibration
from conftest import FakeLLM, layout

ISO = 0.75


def fake_detections(lay, tile_w, origin, width, height):
    """Project a known layout to pixels the way the game draws it, then emit Gemini-style boxes."""
    cal = Calibration(image_w=width, image_h=height, origin_x=origin[0], origin_y=origin[1],
                      tile_w=tile_w, tile_h=tile_w * ISO)
    out = []
    for d in lay.defenses:
        fp = gamedata.footprint(d.type)
        cx, cy = cal.to_image(d.x, d.y)
        w = fp * tile_w
        ymax = cy + fp * tile_w * ISO / 2
        ymin = ymax - fp * tile_w * ISO - tile_w  # sprite is taller than its footprint
        out.append({"type": d.type, "confidence": 0.9,
                    "box_2d": [ymin / height * 1000, (cx - w / 2) / width * 1000,
                               ymax / height * 1000, (cx + w / 2) / width * 1000]})
    return {"town_hall_level": lay.town_hall, "buildings": out}


@pytest.mark.parametrize("tile_w,origin", [(30, (900, -300)), (16, (500, 50)), (22, (640, -100))])
def test_grid_recovered_at_any_zoom(tile_w, origin):
    truth = layout("anti_air_th16")
    resp = fake_detections(truth, tile_w, origin, 1800, 1200)
    got = vision.layout_from_detections(resp, 1800, 1200, name="t", iso_ratio=ISO)
    assert got.town_hall == 16 and len(got.defenses) == len(truth.defenses)
    assert got.calibration.tile_w == pytest.approx(tile_w, rel=0.01)
    rel_truth = sorted(truth.relative_to_town_hall())
    rel_got = sorted(got.relative_to_town_hall())
    for (t1, x1, y1), (t2, x2, y2) in zip(rel_truth, rel_got):
        assert t1 == t2
        assert math.hypot(x1 - x2, y1 - y2) < 0.6


def test_calibration_round_trip():
    cal = Calibration(image_w=100, image_h=100, origin_x=50, origin_y=-10, tile_w=20, tile_h=15)
    gx, gy = cal.to_grid(*cal.to_image(12.5, 30))
    assert (round(gx, 6), round(gy, 6)) == (12.5, 30)


def test_unknown_types_dropped_and_th_fallback():
    resp = {"town_hall_level": None, "buildings": [
        {"type": "Air Defense", "box_2d": [100, 100, 160, 160]},
        {"type": "Decoration", "box_2d": [300, 300, 320, 320]}]}
    got = vision.layout_from_detections(resp, 1000, 1000, name="t", fallback_th=15)
    assert got.town_hall == 15 and [d.type for d in got.defenses] == ["AirDefense"]


def test_only_one_town_hall_kept():
    resp = {"town_hall_level": 12, "buildings": [
        {"type": "TownHall", "box_2d": [400, 400, 500, 500], "confidence": 0.9},
        {"type": "TownHall", "box_2d": [100, 100, 160, 160], "confidence": 0.4},
        {"type": "Cannon", "box_2d": [700, 700, 760, 760]}]}
    got = vision.layout_from_detections(resp, 1000, 1000, name="t")
    assert [d.type for d in got.defenses].count("TownHall") == 1


def test_compact_box_format_and_shrink():
    resp = {"town_hall_level": 12, "buildings": [["Air Defense", 100, 100, 160, 160, 9], ["Cannon", 700, 700, 760, 760]]}
    got = vision.layout_from_detections(resp, 1000, 1000, name="t")
    assert [(d.type, d.level) for d in got.defenses] == [("AirDefense", 9), ("Cannon", None)]
    import io
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (1918, 1078)).save(buf, format="PNG")
    small, mime = vision.shrink(buf.getvalue())
    assert mime == "image/jpeg" and Image.open(io.BytesIO(small)).size == (1280, 719)


def test_no_known_buildings_raises():
    with pytest.raises(vision.VisionError):
        vision.layout_from_detections({"buildings": [{"type": "Statue", "box_2d": [1, 1, 2, 2]}]}, 10, 10, name="t")


def test_read_base_uses_llm_vision(tmp_path):
    from PIL import Image
    import io
    buf = io.BytesIO()
    Image.new("RGB", (1800, 1200)).save(buf, format="PNG")
    truth = layout("anti_ground_th16")
    llm = FakeLLM({"vision": [fake_detections(truth, 20, (900, -100), 1800, 1200)]})
    got = vision.read_base(buf.getvalue(), "image/png", llm, name="shot.png")
    assert llm.calls == ["vision"] and got.image == "shot.png" and got.source == "vision"
    assert len(got.defenses) == len(truth.defenses)


def test_reply_wrapped_in_one_item_list_is_unwrapped():
    from app import llm as llm_mod
    inner = {"town_hall_level": 12, "buildings": [["AirDefense", 100, 100, 160, 160, 9], ["Cannon", 700, 700, 760, 760]]}
    assert llm_mod.normalize([inner], vision=True) == inner
    got = vision.layout_from_detections({"buildings": [inner]}, 1000, 1000, name="t")  # old cached shape
    assert got.town_hall == 12 and len(got.defenses) == 2
