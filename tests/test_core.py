import pytest

from app import airdata, aqi, knowledge
from app.airdata import AirDataError, parse_openmeteo
from app.impact import simulate
from app.planner import make_context
from app.schemas import Profile

from .conftest import mock_air, openmeteo_payload


# ---------- AQI maths ----------
def test_pm25_to_aqi_hits_epa_2024_breakpoints():
    assert [aqi.pm25_to_aqi(x) for x in (0, 9.0, 9.1, 35.4, 35.5, 55.4, 55.5, 125.4, 125.5, 225.4, 225.5, 325.4)] == \
           [0, 50, 51, 100, 101, 150, 151, 200, 201, 300, 301, 500]
    assert aqi.pm25_to_aqi(400) > 500  # extends beyond the table like the EPA does


def test_aqi_roundtrip_and_categories():
    for pm in (5, 20, 40, 100, 180, 300):
        assert abs(aqi.aqi_to_pm25(aqi.pm25_to_aqi(pm)) - pm) < 2.5
    assert [aqi.category_key(x) for x in (0, 50, 51, 150, 151, 300, 301)] == \
           ["good", "good", "moderate", "usg", "unhealthy", "very_unhealthy", "hazardous"]


# ---------- air data ----------
def test_parse_openmeteo_fills_gaps_and_finds_windows():
    now = __import__("datetime").datetime(2026, 11, 29, 8, 5, tzinfo=__import__("datetime").timezone.utc)
    data = openmeteo_payload(hole=14)
    c = parse_openmeteo(data, "Delhi", 28.61, 77.2, now_utc=now - __import__("datetime").timedelta(seconds=19800 - 0) + __import__("datetime").timedelta(0))
    assert len(c.hours) == 24 and c.source == "open-meteo"
    assert c.best.avg_pm25 < c.worst.avg_pm25 and 6 <= c.best.start_hour <= 20


@pytest.mark.parametrize("bad", [{}, {"hourly": {}}, {"hourly": {"time": ["x"], "pm2_5": []}}, {"hourly": {"time": [], "pm2_5": []}}])
def test_parse_openmeteo_rejects_bad_payloads(bad):
    with pytest.raises(AirDataError):
        parse_openmeteo(bad, "x", 1, 1)


def test_client_rounds_coordinates_caches_and_only_calls_allowlisted_hosts(settings):
    calls = []
    air = mock_air(settings, calls=calls)
    a = air.conditions(28.61234, 77.20987, "Delhi")
    air.conditions(28.614, 77.2101, "Delhi")  # same ~1 km cell: served from cache
    assert len(calls) == 1 and a.lat == 28.61
    url = calls[0].url
    assert url.host == "air-quality-api.open-meteo.com" and "28.61" in str(url) and "28.6123" not in str(url)
    air.geocode("Pune")
    assert {c.url.host for c in calls} <= {"air-quality-api.open-meteo.com", "geocoding-api.open-meteo.com"}


def test_client_errors_are_user_friendly(settings):
    with pytest.raises(AirDataError) as e:
        mock_air(settings, status=500).conditions(10, 10)
    assert "enter today's AQI" in str(e.value)
    for q in ("", "a", "x" * 90, "<script>"):
        with pytest.raises(AirDataError) as e2:
            mock_air(settings).geocode(q)
        assert e2.value.status == 422


def test_samples_and_manual():
    d = airdata.sample("delhi_winter", hour=8)
    assert d.category in ("very_unhealthy", "hazardous") and d.source == "sample" and "not live" in d.note
    m = airdata.manual("Home", 250, None, hour=7)
    assert m.now.aqi == 250 and m.source == "manual"
    assert airdata.manual("Home", None, 80.0, hour=7).now.pm25 == 80.0


# ---------- knowledge ----------
def _ctx(p, now, avg, worst, best):
    return knowledge.make_ctx(p, now, avg, worst, best)


def test_clean_air_gets_no_smog_actions():
    ids = {a.id for a in knowledge.select(_ctx(Profile(), "good", "good", "good", "good"))}
    assert not ids & {"windows_closed_smog", "diy_air_box", "n95_outdoors", "smart_ventilation", "shift_outdoor_activity"}


def test_safety_critical_actions_appear_when_relevant():
    ids = {a.id for a in knowledge.select(_ctx(Profile(heating="wood_coal", has_sensitive_health=True), "unhealthy", "unhealthy", "very_unhealthy", "usg"))}
    assert {"heating_safety", "know_warning_signs", "sensitive_action_plan"} <= ids


def test_budget_and_purifier_logic():
    smog = ("unhealthy", "unhealthy", "unhealthy", "unhealthy")
    low = {a.id for a in knowledge.select(_ctx(Profile(budget="low"), *smog))}
    high = {a.id for a in knowledge.select(_ctx(Profile(budget="high"), *smog))}
    owned = {a.id for a in knowledge.select(_ctx(Profile(has_purifier=True), *smog))}
    assert "diy_air_box" in low and "buy_purifier" not in low and "buy_purifier" in high and "use_purifier_well" in owned
    assert all(a.cost != "high" for a in knowledge.select(_ctx(Profile(budget="low"), *smog)))


def test_no_advice_to_exercise_outdoors_when_best_hour_is_unhealthy():
    ids = {a.id for a in knowledge.select(_ctx(Profile(), "hazardous", "very_unhealthy", "hazardous", "very_unhealthy"))}
    assert "shift_outdoor_activity" not in ids and "indoor_exercise" in ids


def test_every_action_is_complete_and_unique():
    ids = [a.id for a in knowledge.ACTIONS]
    assert len(ids) == len(set(ids)) >= 30
    for a in knowledge.ACTIONS:
        assert a.how and a.why and a.title and a.cost in ("free", "low", "medium", "high") and a.evidence in ("strong", "moderate", "limited")


# ---------- impact model ----------
def _impact(p, name="delhi_winter", hour=8):
    c = airdata.sample(name, hour)
    ctx = make_context(p, c)
    return simulate(p, c, smoggy=ctx.smoggy, bad=ctx.bad)


def test_plan_never_increases_exposure_and_range_is_ordered():
    for p in (Profile(), Profile(home_tightness="tight", has_purifier=True, commute="car", can_wfh=True),
              Profile(commute="walk", outdoor_routine="evening", ventilation_habit="mostly_closed")):
        i = _impact(p)
        assert i.plan_avg <= i.baseline_avg and i.reduction_low <= i.reduction_pct <= i.reduction_high


def test_no_benefit_claimed_on_clean_air():
    i = _impact(Profile(), "clean_day")
    assert i.reduction_pct == 0 and i.levers == []


def test_closing_windows_helps_most_for_open_window_habit():
    open_ = _impact(Profile(ventilation_habit="open_all_day", home_tightness="tight"))
    closed = _impact(Profile(ventilation_habit="mostly_closed", home_tightness="tight"))
    assert open_.reduction_pct > closed.reduction_pct


def test_commute_emissions_scale_and_rank():
    short, long = _impact(Profile(commute="car", commute_km=5)), _impact(Profile(commute="car", commute_km=20))
    assert long.commute[0].co2_kg_month == pytest.approx(4 * short.commute[0].co2_kg_month, rel=0.02)
    assert all(o.saving_kg_month > 0 for o in long.commute[1:])
    assert _impact(Profile(commute="wfh")).commute == []
