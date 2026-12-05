from app import engine, nlu
from app.data import place


def plan(a, b, t, by=False, sf=False):
    return engine.make_options(place(a), place(b), t, by, sf)


def test_blue_ridge_to_kothrud_arrive_by_seven():
    opts = plan("blueridge", "kothrud", 19 * 60, by=True)
    best = opts[0]
    assert best["label"] == "optBest"
    assert (best["total"], best["fare"], engine.hhmm(best["depart"])) == (89, 75, "17:26")  # includes the 5 min walkway at District Court
    assert best["arrive"] <= 19 * 60
    legs = [i["leg"] for i in best["items"] if "leg" in i]
    assert legs == ["feeder", "metro", "metro", "feeder"]
    assert best["notes"][0]["k"] == "twoQR"  # Pink line to Aqua line changes operator


def test_options_include_shared_ride_and_bus():
    labels = [o["label"] for o in plan("blueridge", "kothrud", 19 * 60, by=True)]
    assert labels == ["optBest", "optCheap", "optFast", "optPool", "optBus"]


def test_late_night_uses_auto_for_last_leg():
    best = plan("kothrud", "wakad", 22 * 60 + 40)[0]
    assert best["items"][-2]["leg"] == "auto"
    assert any(n["k"] == "late" for n in best["notes"])


def test_after_last_train_falls_back_to_cab():
    best = plan("kothrud", "wakad", 23 * 60 + 30)[0]
    assert best["missed"] and best["items"][1]["leg"] == "cab"


def test_step_free_avoids_long_walks_and_bus_option():
    opts = plan("deccan", "sppu", 15 * 60, sf=True)
    assert all(o["label"] != "optBus" for o in opts)
    assert any(n["k"] == "stepFree" for n in opts[0]["notes"])


def test_same_line_needs_no_change():
    best = plan("pimpri", "swargate", 9 * 60)[0]
    assert len(best["route"]) == 1 and best["route"][0]["line"] == "purple"


def test_fares_and_pooling():
    assert engine.auto_fare(1.0, 720) == 26
    assert engine.auto_fare(6, 60) > engine.auto_fare(6, 720)  # night tariff
    assert engine.pool_each(90) < 90 / 2
    f = engine.fare_check(6, 60)
    assert f["shared_auto_seat"] is None


def test_crowding_levels():
    cl = engine.coach_levels("civilcourt", "aqua", 9 * 60)
    assert len(cl) == 3 and all(0 <= v <= 1 for v in cl)
    assert engine.level_of(0.9) == 2 and engine.level_of(0.6) == 1 and engine.level_of(0.1) == 0


def test_next_trains_never_zero_minutes():
    for r in engine.next_trains("swargate", 18 * 60):
        assert all(m > 0 for m in r["in_min"])


def test_language_and_time_parsing():
    assert nlu.detect_lang("Wakad to Swargate") == "en"
    assert nlu.detect_lang("मला ब्लू रिज वरून कोथरूडला जायचं आहे") == "mr"
    assert nlu.detect_lang("मुझे खराडी से यूनिवर्सिटी जाना है") == "hi"
    places, rest = nlu.find_places("Blue Ridge to Kothrud before 7 pm")
    assert [p["id"] for p in places] == ["blueridge", "kothrud"]
    assert nlu.parse_time(rest) == {"t": 19 * 60, "by": True}
    assert nlu.parse_time("रात्री 10 वाजता")["t"] == 22 * 60
    assert nlu.STEP_FREE.search("आजीसाठी व्हीलचेअर")
