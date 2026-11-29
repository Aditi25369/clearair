"""Transparent exposure model: what your choices change, in numbers you can inspect.

It estimates the PM2.5 a person actually breathes over a typical day, as a breathing-rate-weighted
average of the air they are in. Every assumption is listed in the output and run with weaker and
stronger protection values to give a range, not a single falsely precise number.
Indoor sources (cooking smoke, incense, coils) are NOT modelled.
"""
from __future__ import annotations

from dataclasses import dataclass

from .aqi import WHO_24H
from .schemas import CommuteOption, Conditions, Impact, Lever, Profile

LEISURE_HOURS = (6, 7, 18, 19, 20)       # free hours on a school or work day
COMMUTE_HOURS = (8, 17)
WORK_HOURS = tuple(range(9, 17))
SLEEP_HOURS = (22, 23, 0, 1, 2, 3, 4, 5)
OUTDOOR_OK = 55.4                         # up to "unhealthy for sensitive groups": fine to be active/air rooms
BREATH = {"sleep": 0.7, "rest": 1.0, "exercise": 2.5, "indoor_exercise": 1.8, "walk": 1.8, "cycle": 2.5, "two_wheeler": 1.2}
TRANSIT_IO = {"walk": 1.0, "cycle": 1.0, "two_wheeler": 1.0, "car": 0.7, "bus_metro": 0.85}
CO2_G_PER_KM = {"walk": 0, "cycle": 0, "two_wheeler": 70, "car": 190, "bus_metro": 40, "carpool": 95}
MODE_LABEL = {"walk": "Walk", "cycle": "Cycle", "two_wheeler": "Two-wheeler", "car": "Car (alone)",
              "bus_metro": "Bus or metro", "carpool": "Car shared by 2"}
LEVERS = ("exercise", "ventilation", "purifier", "mask", "wfh")


@dataclass(frozen=True)
class Params:
    closed: dict
    purifier: float
    diy: float
    mask: float
    building: float = 0.6


CENTRAL = Params({"tight": 0.4, "average": 0.6, "leaky": 0.8}, purifier=0.45, diy=0.6, mask=0.5)
WEAK = Params({"tight": 0.55, "average": 0.75, "leaky": 0.95}, purifier=0.6, diy=0.75, mask=0.8)
STRONG = Params({"tight": 0.25, "average": 0.45, "leaky": 0.65}, purifier=0.3, diy=0.45, mask=0.3)


def _baseline_open(p: Profile) -> set[int]:
    return {"open_all_day": set(range(7, 19)), "open_morning": set(range(6, 11)), "mostly_closed": set()}[p.ventilation_habit]


def _purifier_factor(p: Profile, par: Params, plan: bool) -> float:
    if p.has_purifier:
        return par.purifier if plan else 1 - 0.5 * (1 - par.purifier)  # assume partial use today
    if plan:
        return par.diy if p.budget in ("low", "medium") else par.purifier
    return 1.0


def _decide(p: Profile, out: dict[int, float], vulnerable_hint: bool) -> dict:
    free = [h for h in LEISURE_HOURS]
    best_free = min(free, key=lambda h: out[h])
    daytime = [h for h in range(7, 20)]
    best_air = min(daytime, key=lambda h: out[h])
    return {"best_free": best_free, "best_air": best_air, "vulnerable": vulnerable_hint}


def _day(p: Profile, out: dict[int, float], par: Params, plan: bool, on: set[str], dec: dict) -> float:
    """Breathing-weighted mean PM2.5 over 24 h for a baseline or plan day."""
    closed_ratio = par.closed[p.home_tightness]
    open_hours = _baseline_open(p)
    pf = _purifier_factor(p, par, plan=False)
    if plan:
        if "ventilation" in on:
            open_hours = {dec["best_air"]} if out[dec["best_air"]] <= OUTDOOR_OK else set()
        if "purifier" in on:
            pf = _purifier_factor(p, par, plan=True)
    # indoor concentration, first-order approach to its target each hour
    indoor, series = closed_ratio * out[0] * pf, {}
    for h in range(24):
        target = 0.95 * out[h] if h in open_hours else closed_ratio * out[h] * pf
        k = 0.7 if h in open_hours else (0.6 if pf < 1 else 0.35)
        indoor += k * (target - indoor)
        series[h] = indoor
    mask_threshold = 35.5 if dec["vulnerable"] else 55.5
    wfh = plan and "wfh" in on and p.can_wfh and p.commute != "wfh"
    exposures: list[tuple[float, float]] = []
    for h in range(24):
        c, b = series[h], BREATH["sleep"] if h in SLEEP_HOURS else BREATH["rest"]
        if h in WORK_HOURS:
            c = series[h] if (wfh or p.commute == "wfh") else par.building * out[h]
        elif h in COMMUTE_HOURS:
            if wfh or p.commute == "wfh":
                c = series[h]
            else:
                c, b = out[h] * TRANSIT_IO[p.commute], BREATH.get(p.commute, 1.0)
                if plan and "mask" in on and p.commute != "car" and out[h] >= mask_threshold:
                    c *= par.mask
        routine_hour = {"morning": 6, "evening": 18}.get(p.outdoor_routine)
        if p.outdoor_routine != "none":
            move = plan and "exercise" in on
            ex_hour = dec["best_free"] if move and out[dec["best_free"]] <= OUTDOOR_OK else routine_hour
            indoors_instead = move and out[dec["best_free"]] > OUTDOOR_OK
            if indoors_instead and h == routine_hour:
                c, b = series[h], BREATH["indoor_exercise"]
            elif not indoors_instead and h == ex_hour:
                c, b = out[h], BREATH["exercise"]
                if plan and "mask" in on and out[h] >= mask_threshold:
                    c *= par.mask
        exposures.append((c, b))
    return sum(c * b for c, b in exposures) / sum(b for _, b in exposures)


def _commute(p: Profile) -> tuple[list[CommuteOption], str]:
    if p.commute == "wfh" or p.commute_km <= 0:
        return [], "Working from home"
    month_km = 2 * p.commute_km * 22
    cur = CO2_G_PER_KM[p.commute] * month_km / 1000
    options = [CommuteOption(mode=p.commute, label=MODE_LABEL[p.commute] + " (now)", co2_kg_month=round(cur, 1), saving_kg_month=0.0)]
    alts = ["bus_metro", "carpool"] + (["cycle"] if p.commute_km <= 6 else []) + (["walk"] if p.commute_km <= 2.5 else [])
    for m in alts:
        kg = CO2_G_PER_KM[m] * month_km / 1000
        if m != p.commute and kg < cur - 0.05 and not (m == "carpool" and p.commute != "car"):
            options.append(CommuteOption(mode=m, label=MODE_LABEL[m], co2_kg_month=round(kg, 1), saving_kg_month=round(cur - kg, 1)))
    return options, MODE_LABEL[p.commute]


def simulate(p: Profile, cond: Conditions, smoggy: bool = True, bad: bool = True) -> Impact:
    out = {h.hour: h.pm25 for h in cond.hours}
    vulnerable = p.has_young_children or p.has_elderly or p.has_sensitive_health
    dec = _decide(p, out, vulnerable)
    # Claim benefits only when the air calls for action; work-from-home only on genuinely bad days.
    plan_on = (set(LEVERS) if bad else set(LEVERS) - {"wfh"}) if smoggy else set()
    results = {}
    for name, par in (("central", CENTRAL), ("weak", WEAK), ("strong", STRONG)):
        base, plan = _day(p, out, par, False, set(), dec), _day(p, out, par, True, plan_on, dec)
        results[name] = (base, plan, 100 * (base - plan) / base if base else 0.0)
    base, plan, red = results["central"]
    reds = [r[2] for r in results.values()]
    benefits = {}
    for lv in LEVERS:
        if lv in plan_on:
            benefits[lv] = max(0.0, _day(p, out, CENTRAL, True, plan_on - {lv}, dec) - plan)
    total = sum(benefits.values()) or 1.0
    exercise_indoors = out[dec["best_free"]] > OUTDOOR_OK
    names = {
        "exercise": ("indoor_exercise" if exercise_indoors else "shift_outdoor_activity",
                     "Exercise indoors instead" if exercise_indoors else f"Exercise at {dec['best_free']:02d}:00, your cleanest free hour"),
        "ventilation": ("smart_ventilation" if out[dec["best_air"]] <= OUTDOOR_OK else "windows_closed_smog",
                        f"Air rooms once at {dec['best_air']:02d}:00" if out[dec["best_air"]] <= OUTDOOR_OK else "Keep windows closed"),
        "purifier": ("use_purifier_well" if p.has_purifier else ("diy_air_box" if p.budget != "high" else "buy_purifier"),
                     "Run your purifier properly" if p.has_purifier else "Filter indoor air (DIY box or purifier)"),
        "mask": ("n95_outdoors", "Well-fitted N95 outdoors"),
        "wfh": ("wfh_worst_days", "Work from home on the worst days"),
    }
    levers = [Lever(action_id=names[k][0], label=names[k][1], benefit_ugm3=round(v, 1), share_pct=round(100 * v / total))
              for k, v in sorted(benefits.items(), key=lambda kv: -kv[1]) if v >= 0.1]
    opts, cur_label = _commute(p)
    assumptions = [
        "A typical weekday: sleep, a free hour for exercise, a one-hour commute each way, then work or school.",
        f"Closed-home indoor air is about {100 * CENTRAL.closed[p.home_tightness]:.0f}% of outdoor for your home type (range {100 * STRONG.closed[p.home_tightness]:.0f} to {100 * WEAK.closed[p.home_tightness]:.0f}%), and nearly the same as outdoors with windows open.",
        f"A purifier cuts indoor air to about {100 * CENTRAL.purifier:.0f}% (range {100 * STRONG.purifier:.0f} to {100 * WEAK.purifier:.0f}%); a DIY filter box to about {100 * CENTRAL.diy:.0f}%. If you already own a purifier we assume it runs half the time today.",
        f"A well-fitted N95 lets about half through in daily use (range {100 * STRONG.mask:.0f} to {100 * WEAK.mask:.0f}%), because fit is rarely perfect.",
        "You breathe about 2.5 times more air during exercise than at rest, so exercise timing matters most.",
        "Cooking smoke, incense and mosquito coils are not included. In some homes they matter as much as outdoor air.",
        "On a school or work day, activity is moved only into free hours (6 to 8 and 18 to 21). Weekends usually allow the midday window.",
        "This is an estimate for planning, not a measurement. Real homes, traffic and fit vary.",
    ]
    return Impact(
        baseline_avg=round(base, 1), plan_avg=round(plan, 1), reduction_pct=round(red),
        reduction_low=round(min(reds)), reduction_high=round(max(reds)),
        baseline_vs_who=round(base / WHO_24H, 1), plan_vs_who=round(plan / WHO_24H, 1),
        best_free_label=f"{dec['best_free']:02d}:00", levers=levers, assumptions=assumptions,
        commute=opts, commute_current=cur_label)
