"""Deploy script rules: spells timed to the pack, drops pushed out of the attacked side, only units you brought,
at most 4 heroes."""
from app import army, deploy, tactics
from app.analysis import analyze
from app.schemas import DeployStep, Point
from conftest import layout, load_json


def test_spells_wait_for_the_troops():
    entry = Point(x=43.5, y=22)
    # a Freeze 15 tiles in can't be useful at second 0 when the pack lands at 25
    assert deploy.spell_time("Freeze Spell", 0, entry, Point(x=28.5, y=22), 25) >= 25 + 3 + 15 * 0.8 - 1
    assert deploy.spell_time("Rage Spell", 0, entry, Point(x=28.5, y=22), 25) < \
        deploy.spell_time("Poison Spell", 0, entry, Point(x=28.5, y=22), 25)  # Rage leads, Poison waits for CC
    assert deploy.spell_time("Earthquake Spell", 3, entry, Point(x=28.5, y=22), 25) == 3  # goes first by design
    assert deploy.spell_time("Freeze Spell", 90, entry, Point(x=40, y=22), 25) < 40       # a late guess is corrected
    assert deploy.spell_time("Freeze Spell", 90, entry, Point(x=40, y=22), 0, keep_planned=True) == 90  # Queen charge
    # measured from the closest drop lane
    assert deploy.spell_time("Freeze Spell", 0, [entry, Point(x=43.5, y=5)], Point(x=40, y=5), 25) < \
        deploy.spell_time("Freeze Spell", 0, entry, Point(x=40, y=5), 25)


def test_drops_leave_through_the_attacked_side_not_into_a_corner():
    core = Point(x=9, y=8)  # Town Hall near the top corner (seen on a real base)
    p = deploy._out(Point(x=42, y=30), core, 3, "bottom-right")
    assert p.x == 43.5 and p.y == 30  # straight out of the side, same spot along it
    q = deploy._out(Point(x=42, y=30), core, 3)  # old rule (away from the core) drifts toward the bottom corner
    assert q.y > 30


def test_script_matches_the_troop_bar():
    steps = [DeployStep(t=0, kind="troop", unit="Balloon", count=10, x=43, y=20, note="on the edge. go"),
             DeployStep(t=20, kind="hero", unit="Minion Prince", count=1, x=43, y=20, note="on the edge. support"),
             DeployStep(t=25, kind="hero", unit="Archer Queen", count=1, x=43, y=25, note="on the edge. support"),
             DeployStep(t=30, kind="siege", unit="Battle Blimp", count=1, x=43, y=22, note="on the edge. carry")]
    out, notes = deploy.fit_to_brought(steps, {"troops": {"Balloon": 10}, "spells": {},
                                               "heroes": ["Archer Queen", "Royal Champion"], "siege": "Stone Slammer"})
    units = [s.unit for s in out]
    assert "Minion Prince" not in units and "Royal Champion" in units and "Stone Slammer" in units
    assert "Battle Blimp" not in units
    assert any("Minion Prince" in n for n in notes) and any("Stone Slammer" in n for n in notes)


def test_at_most_four_heroes():
    a = analyze(layout("anti_ground_th16"))
    arm = army.from_player(load_json("inputs/profiles/sample_attacker_th16.json"), source="file")
    for sc in tactics.rank(a, arm, top=10):
        assert len(sc.heroes) <= tactics.MAX_HEROES, (sc.name, sc.heroes)
