"""Red no-deploy line on the attack screen: found with OpenCV, markers kept outside it."""
import pytest

cv2 = pytest.importorskip("cv2")
np = pytest.importorskip("numpy")

from app import deploy, redline  # noqa: E402

W, H = 1600, 900
DIAMOND = [(800, 60), (1400, 420), (800, 780), (200, 420)]  # top, right, bottom, left (top/bottom under the UI)


def screen(line=True, lava=True) -> bytes:
    img = np.full((H, W, 3), (40, 90, 120), np.uint8)  # brownish ground
    if line:
        cv2.polylines(img, [np.array(DIAMOND, np.int32)], True, (0, 0, 230), 2)  # thin red line (BGR)
    if lava:
        cv2.circle(img, (120, 650), 60, (0, 0, 230), -1)        # thick red blob: scenery, not the line
        cv2.rectangle(img, (1450, 150), (1560, 260), (0, 20, 220), -1)
    return cv2.imencode(".png", img)[1].tobytes()


def test_finds_the_line_and_ignores_lava():
    line = redline.find(screen())
    assert line and line["pixels"] > redline.MIN_LINE_PX
    xs = [u * W for u, _ in line["hull"]]
    assert 190 < min(xs) < 215 and 1385 < max(xs) < 1410  # the diamond, not the lava blobs further out
    assert min(v for _, v in line["hull"]) * H < 70        # hidden top tip extrapolated above the banner cut


def test_faint_countdown_line_and_offaxis_scenery():
    """During the 30 s countdown the line is faint (blended with the ground); a flat red scenery streak is no line."""
    img = np.full((H, W, 3), (84, 139, 170), np.uint8)                                  # sunlit ground (BGR)
    cv2.polylines(img, [np.array(DIAMOND, np.int32)], True, (61, 102, 187), 2)          # faint line, hue ~10
    cv2.line(img, (20, 520), (75, 534), (40, 60, 200), 2)                                # off-axis red streak
    line = redline.find(cv2.imencode(".png", img)[1].tobytes())
    assert line is not None
    assert min(u * W for u, _ in line["hull"]) > 150  # the streak at the screen edge was not taken as line


def test_snap_puts_markers_just_outside_and_tappable():
    line = redline.find(screen(lava=False))
    aspect = W / H
    hull = deploy._hull([(u, v / aspect) for u, v in line["hull"]])
    steps = [{"kind": "troop", "u": 0.95, "v": 0.47, "x": 43.5, "y": 5},    # far out in the grass
             {"kind": "troop", "u": 0.50, "v": 0.95, "x": 43.5, "y": 43.5},  # under the troop bar
             {"kind": "hero", "u": 0.60, "v": 0.50, "x": 30, "y": 22},       # inside the base
             {"kind": "spell", "u": 0.5, "v": 0.5, "x": 22, "y": 22}]
    redline.snap_to_line(steps, line)
    for s in steps[:3]:
        d = deploy._signed_dist(hull, s["u"], s["v"] / aspect)
        assert redline.MARGIN * 0.8 <= d <= redline.MARGIN * 2.5, s   # just outside: where a player drops
        assert redline.visible(s["u"], s["v"]), s                       # never under the banner/bar/buttons
    assert (steps[3]["u"], steps[3]["v"]) == (0.5, 0.5)


def test_snap_spreads_drops_along_the_attacked_side():
    line = redline.find(screen(lava=False))
    steps = [{"kind": "troop", "u": 0.9, "v": 0.5, "x": 43.5, "y": y} for y in (6, 16, 26)]
    redline.snap_to_line(steps, line, "bottom-right")
    us = [s["u"] for s in steps]
    assert us[0] > us[1] > us[2]  # right corner -> bottom corner: distinct spots, in order
    assert all(u > 0.5 and v > 0.45 for u, v in ((s["u"], s["v"]) for s in steps))  # on the bottom-right side


def test_no_line_no_result():
    assert redline.find(screen(line=False)) is None


def test_markers_end_up_outside_the_line():
    line = redline.find(screen(lava=False))
    steps = [{"kind": "troop", "u": 0.5, "v": 0.45}, {"kind": "hero", "u": 0.3, "v": 0.4},
             {"kind": "troop", "u": 0.5, "v": 0.09}, {"kind": "spell", "u": 0.5, "v": 0.5},
             {"kind": "troop", "u": 0.05, "v": 0.5}]
    moved = redline.keep_outside(steps, line)
    assert moved == 3
    aspect = W / H
    hull = deploy._hull([(u, v / aspect) for u, v in line["hull"]])
    for s in steps:
        if s["kind"] == "spell":
            assert (s["u"], s["v"]) == (0.5, 0.5)  # spells are cast inside: untouched
            continue
        assert deploy._signed_dist(hull, s["u"], s["v"] / aspect) >= redline.MARGIN - 1e-3, s
        assert redline.TOP_UI <= s["v"] <= redline.BOTTOM_UI, s  # never under the banner or the troop bar
