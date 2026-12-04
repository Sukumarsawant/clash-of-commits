from app import gamedata
from app.army import spell_housing, troop_housing


def test_tactics_reference_known_units_and_fit_reference_army():
    troops, spells = gamedata.troops(), gamedata.spells()
    for t in gamedata.tactics():
        for name in t["army_ref"]:
            assert name in troops, (t["id"], name)
        for name in t["spells_ref"]:
            assert name in spells, (t["id"], name)
        assert troop_housing(t["army_ref"]) <= 320, t["id"]
        assert spell_housing(t["spells_ref"]) <= 11, t["id"]
        assert set(t["core"]) <= set(t["army_ref"]), t["id"]
        for sp in t["spell_plan"]:
            assert sp["spell"] in t["spells_ref"], (t["id"], sp["spell"])


def test_canonical_building_aliases():
    assert gamedata.canonical_building("Air Defense") == "AirDefense"
    assert gamedata.canonical_building("x-bow") == "XBow"
    assert gamedata.canonical_building("inferno") == "InfernoTower"
    assert gamedata.canonical_building("Statue") == "Other"


def test_capacity_clamps():
    assert gamedata.capacity(30) == gamedata.capacity(17)
    assert gamedata.capacity(1) == gamedata.capacity(7)


def test_defenses_define_positive_max_level():
    for name, info in gamedata.defenses().items():
        if info["dps"] > 0:
            assert isinstance(info.get("max_level"), int) and info["max_level"] > 0, name
