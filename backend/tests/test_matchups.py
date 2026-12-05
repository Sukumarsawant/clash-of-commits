"""Scout Critic, troop matchups, base-tailored armies and the Critic's matchup checks (no network, no key)."""
import math

from app import army, composer, gamedata, guardrails, memory, scout_check, tactics
from app.agents.base import Ctx
from app.analysis import analyze
from app.graph import run_battle
from app.guardrails import Control
from app.schemas import BaseLayout, Defense
from conftest import FakeLLM, layout, load_json
from test_scout import png
from test_vision import fake_detections


def attacker():
    return army.from_player(load_json("inputs/profiles/sample_attacker_th16.json"), source="file")


def full_th16(source="json", **extra) -> BaseLayout:
    """A complete-ish TH16 base built from th_caps.json counts, in a ring around the Town Hall."""
    defs = [Defense(type="TownHall", x=22, y=22), Defense(type="ClanCastle", x=22, y=26)]
    k = 0
    for t in gamedata.th_buildings():
        n = gamedata.expected_count(t, 16) or 0
        if t in ("TownHall", "ClanCastle", "HiddenTesla", "SpellTower", "BuilderHut", "MultiArcherTower",
                 "RicochetCannon"):
            continue
        for _ in range(n):
            ring = 5 + (k % 3) * 4
            ang = k * 0.7
            defs.append(Defense(type=t, x=round(22 + ring * math.cos(ang), 1), y=round(22 + ring * math.sin(ang), 1)))
            k += 1
    return BaseLayout(name="full", town_hall=16, defenses=defs, source=source, **extra)


# ---------- game data ----------

def test_th_caps_cover_every_defense_and_levels_are_sane():
    for t in gamedata.defenses():
        if t in ("SpellTower",):
            continue
        assert gamedata.max_level_at(t, 17) is not None, t
    assert gamedata.expected_count("Monolith", 12) == 0 and gamedata.expected_count("Monolith", 16) == 1
    assert gamedata.max_level_at("InfernoTower", 16) == 10
    assert gamedata.typical_level("InfernoTower", 16) == 9
    for name, p in gamedata.troops().items():
        assert p["role"] in ("main", "tank", "support", "wallbreak", "cleanup", "loot"), name
        assert p["hp"] > 0 and 0 <= p["power"] <= 1, name


# ---------- Scout Critic (deterministic) ----------

def test_scout_check_fixes_misreads_and_reports_gaps():
    lay = BaseLayout(name="v", town_hall=12, source="vision", defenses=[
        Defense(type="TownHall", x=22, y=22),
        Defense(type="Monolith", x=10, y=10),                       # TH12 has no Monolith -> dropped
        Defense(type="InfernoTower", x=18, y=18, level=9),          # above the TH12 cap (6) -> clamped
        Defense(type="InfernoTower", x=18.5, y=18.2, confidence=0.4),  # same building twice -> dropped
        Defense(type="EagleArtillery", x=26, y=26), Defense(type="EagleArtillery", x=14, y=26, confidence=0.3),
    ])
    fixed, rep = scout_check.review(lay)
    types = [d.type for d in fixed.defenses]
    assert "Monolith" not in types and types.count("InfernoTower") == 1 and types.count("EagleArtillery") == 1
    assert next(d for d in fixed.defenses if d.type == "InfernoTower").level == 6
    assert rep.extra == {"Monolith": 1, "EagleArtillery": 1}
    assert rep.missing["AirDefense"] == 4 and rep.missing["InfernoTower"] == 2
    assert "HiddenTesla" not in rep.missing  # not visible when scouting
    assert rep.confidence < scout_check.RESCOUT_BELOW and not rep.trusted_source
    assert "AirDefense" in scout_check.rescout_hint(rep, 12)
    gap, names = scout_check.unseen_pressure(rep, "air")
    assert gap > 0.5 and any("AirDefense" in n for n in names)


def test_full_base_reads_confidently_and_trusted_layouts_are_not_penalised():
    _, rep = scout_check.review(full_th16())
    assert rep.confidence >= 0.9 and not rep.missing.get("AirDefense")
    _, rep2 = scout_check.review(layout("anti_ground_th16"))  # player's own JSON: gaps reported, no score penalty
    assert rep2.trusted_source and rep2.missing.get("AirDefense") == 2
    assert scout_check.unseen_pressure(rep2, "air") == (0.0, [])


def test_defense_intel_has_levels_ranges_and_profiles():
    a = analyze(layout("anti_air_th16"))
    inf = next(d for d in a.defenses if d.type == "InfernoTower")
    assert inf.level == 9 and inf.level_source == "estimated" and inf.anti_tank and inf.range_max == 9
    sc = next(d for d in a.defenses if d.type == "Scattershot")
    assert sc.splash and sc.range_min == 3 and sc.targets == "both"
    assert {d.side for d in a.defenses} <= {"top-left", "top-right", "bottom-right", "bottom-left", "core"}


# ---------- matchups and composed armies ----------

def test_air_troops_fit_worse_on_anti_air_bases():
    arm = attacker()
    aa = composer.troop_fits(analyze(layout("anti_air_th16")), arm)
    ag = composer.troop_fits(analyze(layout("anti_ground_th16")), arm)
    for air in ("Balloon", "Dragon", "Electro Dragon"):
        assert aa[air].base_fit < ag[air].base_fit, air
    assert aa["Root Rider"].why and any("TH16" in w for w in aa["Root Rider"].why)


def test_splash_hurts_swarms_and_infernos_hurt_tanks():
    arm = attacker()
    plain = full_th16().defenses  # a full base, so extra defenses read as "harder than usual"
    splash = plain + [Defense(type="BombTower", x=20, y=26), Defense(type="BombTower", x=26, y=20),
                      Defense(type="WizardTower", x=18, y=28), Defense(type="WizardTower", x=28, y=18)]
    inferno = plain + [Defense(type="InfernoTower", x=20, y=26), Defense(type="InfernoTower", x=26, y=20),
                       Defense(type="Monolith", x=22, y=18)]
    f0, fs, fi = (composer.troop_fits(analyze(BaseLayout(name="t", town_hall=16, defenses=d)), arm)
                  for d in (plain, splash, inferno))
    # Hogs (small) suffer more from splash than P.E.K.K.A (big); P.E.K.K.A suffers more from Infernos/Monolith
    assert (f0["Hog Rider"].base_fit - fs["Hog Rider"].base_fit) > (f0["P.E.K.K.A"].base_fit - fs["P.E.K.K.A"].base_fit)
    assert (f0["P.E.K.K.A"].base_fit - fi["P.E.K.K.A"].base_fit) > (f0["Hog Rider"].base_fit - fi["Hog Rider"].base_fit)


def test_troop_level_from_api_changes_the_fit():
    a = analyze(layout("anti_air_th16"))
    p = load_json("inputs/profiles/sample_attacker_th16.json")
    for t in p["troops"]:
        if t["name"] == "Root Rider":
            t["level"] = 1
    weak = composer.troop_fits(a, army.from_player(p, source="file"))
    strong = composer.troop_fits(a, attacker())
    assert weak["Root Rider"].score < strong["Root Rider"].score - 0.5


def test_composed_armies_fit_the_camps_and_follow_the_base():
    arm = attacker()
    for base in ("anti_air_th16", "anti_ground_th16"):
        a = analyze(layout(base))
        custom = composer.compose(a, arm)
        assert {t["path"] for t in custom} == {"air", "ground"}
        for t in custom:
            assert set(t["army_ref"]) <= set(arm.troops), t["id"]
            assert 0.9 * arm.capacity_troops <= tactics.troop_housing(t["army_ref"]) <= arm.capacity_troops, t["id"]
            assert tactics.spell_housing(t["spells_ref"]) <= arm.capacity_spells, t["id"]
            assert set(t["core"]) <= set(t["army_ref"]) and t["custom"]
            assert t["spells_ref"].get("Freeze Spell"), t["id"]  # Infernos/Monolith present
        ids = [t["id"] for t in custom]
        assert len(ids) == len(set(ids))
    # no Inferno / Monolith / Scattershot / Eagle -> no Freeze in a composed army
    easy = BaseLayout(name="e", town_hall=16, defenses=[Defense(type="TownHall", x=22, y=22)] +
                      [Defense(type="Cannon", x=14 + 2 * i, y=14) for i in range(6)])
    for t in composer.compose(analyze(easy), arm):
        assert "Freeze Spell" not in t["spells_ref"], t["id"]


def test_fixed_custom_army_is_not_recomposed():
    custom = army.from_custom(load_json("inputs/armies/custom_qc_hybrid.json"))
    assert composer.compose(analyze(layout("anti_air_th16")), custom) == []


def test_presets_and_tailored_plans_compete_on_one_score():
    arm = attacker()
    for base in ("anti_air_th16", "anti_ground_th16"):
        ranked = tactics.rank(analyze(layout(base)), arm, top=6)
        assert any(s.custom for s in ranked) and any(not s.custom for s in ranked), base
        for s in ranked:
            assert s.matchup and set(s.matchup) <= set(s.army)
            assert s.core and set(s.core) <= set(s.army) | set(s.heroes) | set(s.missing)
    # a famous preset still wins when it suits the base
    assert not tactics.rank(analyze(layout("anti_ground_th16")), arm)[0].custom


# ---------- the Critic's matchup checks ----------

def _scenario(a, arm, **upd):
    s = tactics.rank(a, arm, top=1)[0]
    return s.model_copy(update=upd)


def test_critic_blocks_countered_army_and_weak_core_troops():
    arm = attacker()
    a = analyze(layout("anti_air_th16"))
    s = _scenario(a, arm)
    bad = s.model_copy(update={"matchup": {n: -1.0 for n in s.army}})
    msgs = [(i.severity, i.message) for i in guardrails.check(bad, a, arm, [], None)]
    assert any(sev == "block" and "countered by the base" in m for sev, m in msgs)
    assert any("is countered here" in m for _, m in msgs)

    p = load_json("inputs/profiles/sample_attacker_th16.json")
    core = s.core[0]
    for t in p["troops"]:
        if t["name"] == core:
            t["level"] = 1
    weak = army.from_player(p, source="file")
    assert any(i.severity == "block" and "too weak" in i.message for i in guardrails.check(s, a, weak, [], None))


def test_critic_checks_freeze_coverage_walls_and_space():
    arm = attacker()
    a = analyze(layout("anti_ground_th16"))
    s = _scenario(a, arm)
    no_freeze = s.model_copy(update={"spells": {k: v for k, v in s.spells.items() if k != "Freeze Spell"}})
    assert any("Freeze" in i.message for i in guardrails.check_matchup(no_freeze, a, arm))
    walled = s.model_copy(update={"path": "ground", "core": ["P.E.K.K.A"], "army": {"P.E.K.K.A": 12},
                                  "siege": "Stone Slammer", "spells": {"Rage Spell": 4}, "housing": 300})
    msgs = [i.message for i in guardrails.check_matchup(walled, a, arm)]
    assert any("through walls" in m for m in msgs)
    small = s.model_copy(update={"housing": 200, "spell_housing": 6})
    msgs = [i.message for i in guardrails.check_matchup(small, a, arm)]
    assert any("camp space" in m for m in msgs) and any("slots" in m for m in msgs)


# ---------- the Scout Critic in the agent team ----------

def test_scout_critic_sends_the_scout_back_once_and_keeps_the_better_reading():
    truth = layout("anti_ground_th16")
    partial = truth.model_copy(update={"defenses": [d for d in truth.defenses
                                                    if d.type not in ("AirDefense", "InfernoTower", "XBow")]})
    first = fake_detections(partial, 22, (900, 80), 1800, 1200)
    second = fake_detections(truth, 22, (900, 80), 1800, 1200)
    llm = FakeLLM({"vision": [first, second], "strategist": [{}], "Critic": [{"issues": []}]})
    events = []
    img = {"name": "scout.png", "bytes": png(), "mime": "image/png"}
    final = run_battle({"image": img, "armory": attacker(), "rules": []},
                       Ctx(emit=events.append, llm=llm, stats_fn=memory.tactic_stats), Control())
    sc = [e for e in events if e.agent == "Scout Critic"]
    assert sc[0].rejected and "REJECTED the reading" in sc[0].content and "AirDefense" in sc[0].content
    assert not sc[-1].rejected and "APPROVED the reading" in sc[-1].content
    assert llm.calls.count("vision") == 2
    rep = final["analysis"].scout_report
    # the base really has 2 of a TH16's 4 Air Defenses: the first look saw none
    assert rep.rescouted and rep.missing.get("AirDefense") == 2 and rep.confidence >= scout_check.RESCOUT_BELOW
    assert final["approved"] and final["scenarios"]
    # the better (second) reading is now the cached one for this screenshot
    from app import vision
    lay, meta = vision.read_base_full(img["bytes"], img["mime"], llm, name="again")
    assert meta["cached"] and sum(d.type == "AirDefense" for d in lay.defenses) == 2


def test_no_rescout_without_key_or_for_trusted_layouts():
    events = []
    final = run_battle({"layout": layout("anti_ground_th16"), "armory": attacker(), "rules": []},
                       Ctx(emit=events.append), Control())
    sc = [e for e in events if e.agent == "Scout Critic"]
    assert len(sc) == 1 and "APPROVED the reading" in sc[0].content and "Defenses:" in sc[0].content
    assert final["analysis"].scout_report.trusted_source
    matchups = next(e for e in events if e.agent == "Tactician" and e.data and "matchups" in e.data)
    assert "Composed for this base" in matchups.content


# ---------- Electro Dragons: chain lightning is judged on how the base is packed ----------

def _packed_th16():
    """A full, tightly packed TH16 (our own ideal placement): lots of buildings within chain-lightning reach."""
    from app import village as vg
    from app.schemas import Village
    placed, _ = vg.place(Village(town_hall=16))
    return BaseLayout(name="packed", town_hall=16,
                      defenses=[Defense(type=p.type, x=p.x, y=p.y, level=None) for p in placed if p.type != "Wall"])


def test_cluster_feature_reads_how_tightly_buildings_are_packed():
    packed = analyze(_packed_th16())
    assert packed.features["cluster"] > 0.3
    assert analyze(layout("anti_air_th16")).features["cluster"] == 0.0   # a partial reading is "unknown", not "sparse"


def test_electro_dragon_gains_on_packed_bases_and_when_air_defenses_are_bunched():
    arm = attacker()
    packed = composer.troop_fits(analyze(_packed_th16()), arm)
    assert any("tightly packed" in w for w in packed["Electro Dragon"].why)
    # relative to the other big fliers it does better on a packed base than on a spread-out one
    sparse = composer.troop_fits(analyze(layout("anti_air_th16")), arm)
    gap_packed = packed["Electro Dragon"].base_fit - packed["Dragon"].base_fit
    gap_sparse = sparse["Electro Dragon"].base_fit - sparse["Dragon"].base_fit
    assert gap_packed > gap_sparse
    # bunched Air Defenses: one chain hits several of them; and it then beats Dragons and Balloons
    ag = composer.troop_fits(analyze(layout("anti_ground_th16")), arm)
    assert any("bunched Air Defenses" in w for w in ag["Electro Dragon"].why)
    assert ag["Electro Dragon"].base_fit > ag["Dragon"].base_fit and ag["Electro Dragon"].base_fit >= ag["Balloon"].base_fit


def test_electro_dragons_are_not_forced_everywhere():
    arm = attacker()
    aa = composer.troop_fits(analyze(layout("anti_air_th16")), arm)
    assert aa["Electro Dragon"].base_fit < aa["Lava Hound"].base_fit < 1.0     # on an anti-air base other plans still lead
    assert not any("chain" in w for w in aa["Electro Dragon"].why)               # no penalty just for a spread-out base
    mixes = [t for t in composer.compose(analyze(layout("anti_ground_th16")), arm) if "Electro Dragon" in t["army_ref"]]
    assert mixes and mixes[0]["core"][0] == "Electro Dragon"                     # and it leads a tailored army where it fits
    assert next(t for t in gamedata.tactics() if t["id"] == "edrag_dragon_mix")["army_ref"]["Electro Dragon"] == 6
