"""Curated action library. The AI may only choose and personalise these; it cannot invent advice.

Each entry says what to do, why it works, how strong the evidence is, what it costs, and
when it applies. Evidence labels are deliberately conservative.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from .aqi import severity
from .schemas import Profile


@dataclass(frozen=True)
class Ctx:
    p: Profile
    now_sev: int     # severity index (0 good .. 5 hazardous) right now
    avg_sev: int     # for today's average
    worst_sev: int   # in the worst 2-hour window
    best_sev: int    # in the cleanest 2-hour window

    @property
    def smoggy(self) -> bool:
        return max(self.now_sev, self.worst_sev, self.avg_sev) >= 2

    @property
    def bad(self) -> bool:
        return max(self.now_sev, self.avg_sev) >= 3

    @property
    def vulnerable(self) -> bool:
        p = self.p
        return p.has_young_children or p.has_elderly or p.has_sensitive_health


def make_ctx(p: Profile, now_cat: str, avg_cat: str, worst_cat: str, best_cat: str) -> Ctx:
    return Ctx(p, severity(now_cat), severity(avg_cat), severity(worst_cat), severity(best_cat))


@dataclass(frozen=True)
class Action:
    id: str
    title: str
    group: str  # routine | indoor | mobility | cooking_heating | community | health
    cost: str
    effort: str
    impact: str
    evidence: str
    how: tuple[str, ...]
    why: str
    when: Callable[[Ctx], bool]
    caution: str = ""
    audiences: tuple[str, ...] = ("family", "school", "community")
    prio: int = 0


A = Action
ACTIONS: list[Action] = [
    # ---------------- routine ----------------
    A("shift_outdoor_activity", "Move outdoor exercise and play to the cleanest window", "routine", "free", "easy", "high", "strong",
      ("Use the cleanest 2-hour window shown in your forecast for walks, play and errands.",
       "Avoid the worst window and the hours right after sunset when smog often builds."),
      "You breathe 2 to 3 times more air when active, so doing it when the air is cleaner cuts your dose directly.",
      lambda c: c.smoggy and (c.p.outdoor_routine != "none" or c.p.has_school_age or c.p.has_young_children) and c.best_sev <= 2),
    A("indoor_exercise", "Swap outdoor exercise for indoor movement", "routine", "free", "easy", "high", "moderate",
      ("Do stretching, yoga, skipping or stair-climbing at home.", "Keep children's play indoors until the air improves."),
      "When even the cleanest window is unhealthy, the safest option is to avoid heavy breathing outdoors.",
      lambda c: (c.best_sev >= 3 or c.now_sev >= 4) and (c.p.outdoor_routine != "none" or c.p.has_school_age or c.p.has_young_children)),
    A("morning_forecast_habit", "Check the forecast each morning and set three times", "routine", "free", "easy", "medium", "moderate",
      ("Look at the hourly forecast once a day.", "Pick: when to air rooms, when to go out, when to stay in.", "Share it in the family or building group."),
      "Smog changes hour by hour; a two-minute plan beats guessing.",
      lambda c: True),
    A("n95_outdoors", "Wear a well-fitted N95 or FFP2 mask for unavoidable time outside", "routine", "low", "moderate", "medium", "moderate",
      ("Choose N95, KN95 or FFP2 without a loose fit; cover nose and chin.", "Do a quick seal check: no air leaking at the edges.", "Replace when damp, dirty or hard to breathe through."),
      "Good respirators filter most fine particles, but only if they seal against the face.",
      lambda c: (c.worst_sev >= 3 or (c.vulnerable and c.worst_sev >= 2))
      and (c.p.commute in ("walk", "cycle", "two_wheeler", "bus_metro") or c.p.outdoor_routine != "none"),
      caution="Not for children under 2. For older children use a child-sized respirator; cloth and surgical masks filter far less. A mask does not replace avoiding the worst hours."),
    A("trip_chaining", "Combine errands into one trip", "routine", "free", "easy", "low", "limited",
      ("Plan one loop instead of several trips.", "Go in the cleaner window."),
      "Less time outside and fewer vehicle trips both help.", lambda c: c.smoggy and c.p.commute != "wfh"),
    A("wfh_worst_days", "Work or study from home on the worst days", "routine", "free", "easy", "high", "moderate",
      ("Ask for flexible work on very unhealthy days.", "Keep windows closed and run a purifier where you work."),
      "It removes commute exposure and trips, which is often your highest-exposure time of day.",
      lambda c: c.p.can_wfh and c.p.commute != "wfh" and max(c.now_sev, c.avg_sev) >= 3),
    A("shift_commute_flexibly", "Shift your commute away from the worst traffic if you can", "routine", "free", "moderate", "low", "limited",
      ("Leave 30 to 60 minutes earlier or later.", "Choose quieter lanes over main roads."),
      "Roadside air is usually worst at rush hour.",
      lambda c: c.smoggy and c.p.commute in ("walk", "cycle", "two_wheeler", "bus_metro")),
    # ---------------- indoor ----------------
    A("smart_ventilation", "Air your home once, in the cleanest window", "indoor", "free", "easy", "medium", "strong",
      ("Open windows for 10 to 20 minutes when the forecast is cleanest.", "Close them before the evening build-up.", "Skip airing if outdoor air is not cleaner than indoors."),
      "Homes need fresh air, but opening up during the worst hours brings smog inside.",
      lambda c: c.smoggy and c.best_sev <= 2),
    A("windows_closed_smog", "Keep windows closed through the smog and filter indoors", "indoor", "free", "easy", "high", "strong",
      ("Close windows and vents facing the road.", "Clean the air indoors (purifier or DIY filter box) instead of airing."),
      "When even the cleanest hour is unhealthy, opening windows lets in more particles than a closed home keeps out.",
      lambda c: c.smoggy and c.best_sev >= 3),
    A("seal_gaps", "Seal the gaps around doors and windows", "indoor", "low", "moderate", "medium", "moderate",
      ("Fit draught strips or foam tape on doors and windows.", "Cover unused vents with tape or cloth.", "Close the gap under doors with a rolled towel."),
      "Leaky homes let outdoor particles flow in; sealing slows that.",
      lambda c: c.smoggy and c.p.home_tightness != "tight"),
    A("use_purifier_well", "Run your air purifier in the room you use most", "indoor", "free", "easy", "high", "strong",
      ("Keep doors and windows closed in that room.", "Run it all evening and through the night in the bedroom.", "Clean or replace filters on schedule."),
      "A purifier with a HEPA filter removes fine particles from the air you actually breathe.",
      lambda c: c.p.has_purifier and c.smoggy),
    A("diy_air_box", "Build a low-cost DIY air filter box", "indoor", "low", "moderate", "high", "moderate",
      ("Tape four MERV-13 (or better) filters into a cube around a box fan, with a fifth on top.", "Run it on low in the main room with the doors closed.", "Replace filters when visibly dirty."),
      "Tests of this 'Corsi-Rosenthal box' design show strong particle removal for the price of a fan and filters.",
      lambda c: (not c.p.has_purifier) and c.smoggy and c.p.budget in ("low", "medium"),
      caution="Use a fan in good condition on a stable surface, away from curtains, and never leave a damaged cord plugged in."),
    A("buy_purifier", "Buy a HEPA air purifier matched to your room", "indoor", "high", "easy", "high", "strong",
      ("Choose a unit rated for your room size (check the clean-air delivery rate).", "Avoid devices that make ozone or 'ions'.", "Budget for replacement filters."),
      "A correctly sized HEPA purifier is the most reliable way to clean indoor air.",
      lambda c: (not c.p.has_purifier) and c.smoggy and c.p.budget == "high"),
    A("no_ozone_gadgets", "Avoid ozone generators and 'ionizer' air cleaners", "indoor", "free", "easy", "medium", "strong",
      ("Skip devices that advertise ozone, 'ionic' or 'activated oxygen' cleaning.",),
      "Ozone is itself a lung irritant, so these gadgets can make indoor air worse.",
      lambda c: c.smoggy),
    A("no_indoor_smoke", "Skip incense, mosquito coils, candles and smoking indoors", "indoor", "free", "easy", "medium", "strong",
      ("Use nets, screens or electric repellents instead of coils.", "Smoke outdoors, away from children."),
      "These sources release large amounts of fine particles in a small space.", lambda c: c.smoggy),
    A("damp_dust", "Clean dust with a damp cloth or mop", "indoor", "free", "easy", "low", "moderate",
      ("Wipe and wet-mop instead of dry sweeping.", "Use a vacuum with a HEPA filter if you have one."),
      "Dry sweeping lifts settled dust back into the air.", lambda c: c.smoggy),
    # ---------------- cooking and heating ----------------
    A("cook_with_ventilation", "Cook with the exhaust on and at lower heat", "cooking_heating", "free", "easy", "medium", "moderate",
      ("Switch on the chimney or exhaust fan that vents outdoors.", "Prefer steaming and boiling to deep frying on smoggy days.", "Close the kitchen door to keep fumes out of bedrooms."),
      "Cooking is a major indoor particle source.", lambda c: c.smoggy,
      caution="Without an exhaust, crack a window only if outside air is cleaner than your kitchen."),
    A("clean_cooking_switch", "Move from wood, dung or kerosene to a cleaner cooking fuel", "cooking_heating", "medium", "hard", "high", "strong",
      ("Ask your local authority about clean-cooking schemes and subsidies.", "Even partial use of LPG, PNG or induction cuts smoke indoors.", "Cook outdoors or with strong ventilation in the meantime."),
      "Smoky cooking fuels are among the largest sources of household air pollution worldwide.",
      lambda c: c.p.cooking in ("biomass", "kerosene"), prio=3),
    A("heating_safety", "Heat your home without burning fuel in closed rooms", "cooking_heating", "low", "moderate", "high", "strong",
      ("Never burn coal, charcoal or wood in a closed room: carbon monoxide can kill silently.", "Use layers, blankets, door-draught seals and an electric heater or room warmer instead.", "Fit a carbon-monoxide alarm if any fuel heater is used."),
      "Smoke particles and carbon monoxide build up fast in sealed rooms.",
      lambda c: c.p.heating in ("wood_coal", "gas", "other"), prio=6,
      caution="Never sleep with an unvented fuel heater running."),
    # ---------------- mobility ----------------
    A("transit_or_carpool", "Use metro, bus or a shared ride for part of your commute", "mobility", "free", "moderate", "medium", "strong",
      ("Replace even two or three trips a week.", "Share a car or ride with colleagues or neighbours."),
      "Fewer vehicles on the road cuts tailpipe and road-dust emissions and your own climate impact.",
      lambda c: c.p.commute in ("car", "two_wheeler") and c.p.commute_km >= 2, audiences=("family", "community")),
    A("no_idling", "Switch the engine off when waiting", "mobility", "free", "easy", "low", "moderate",
      ("Turn off the engine at long red lights, crossings and while waiting.", "Ask school gates and shops to be 'no-idling zones'."),
      "Idling emits fumes and burns fuel while going nowhere.", lambda c: c.p.commute in ("car", "two_wheeler") or c.p.audience != "family"),
    A("maintain_vehicle", "Keep your vehicle tuned and its emission certificate valid", "mobility", "low", "easy", "low", "moderate",
      ("Service on schedule and keep tyres inflated.", "Renew the pollution-under-control certificate on time."),
      "A well-maintained engine emits less per kilometre.", lambda c: c.p.commute in ("car", "two_wheeler")),
    A("walk_short_trips", "Walk or cycle short trips on quiet streets, in cleaner hours", "mobility", "free", "easy", "low", "moderate",
      ("Choose side streets and park paths.", "Skip it on the worst days or wear a respirator."),
      "Active travel has no tailpipe and helps health; exposure is lowest away from traffic.",
      lambda c: c.p.commute in ("car", "two_wheeler", "bus_metro") and c.worst_sev <= 3),
    # ---------------- community ----------------
    A("no_open_burning", "Do not burn leaves, trash or crop waste; avoid crackers", "community", "free", "easy", "high", "strong",
      ("Compost or hand over dry leaves and waste for collection.", "Ask neighbours and guards to stop trash fires.", "Choose low-smoke celebrations; fireworks cause short, severe spikes."),
      "Open burning is a major winter source of fine particles in many cities and it is fully avoidable.",
      lambda c: c.smoggy, prio=2),
    A("report_burning_dust", "Report open burning and dusty construction", "community", "free", "easy", "medium", "moderate",
      ("Note the place and time and use your city's helpline or app.", "Ask sites to cover materials and sprinkle water."),
      "Local rules exist for both; reports help enforcement.", lambda c: c.smoggy and c.p.audience in ("community", "school")),
    A("neighbour_alert_circle", "Start a smog alert circle in your building or street", "community", "free", "easy", "medium", "moderate",
      ("Share the daily forecast in a group chat.", "Check on older neighbours and people with lung or heart conditions.", "Pool a bulk order of N95s or filters."),
      "Vulnerable people are protected faster when neighbours look out for each other.",
      lambda c: c.smoggy, audiences=("family", "community")),
    A("clean_air_room", "Set up a clean-air room for children and elders", "community", "medium", "moderate", "high", "moderate",
      ("Pick one room in a hall, school or society office and keep doors shut.", "Run purifiers or DIY filter boxes there.", "Open it on the worst days."),
      "One well-filtered room gives the most vulnerable people a refuge when the air is bad.",
      lambda c: c.avg_sev >= 3 and c.p.audience in ("community", "school")),
    A("school_aqi_protocol", "Link school outdoor activity to the air quality", "community", "free", "easy", "high", "moderate",
      ("Moderate air: normal play. Unhealthy for sensitive groups: shorter, gentler outdoor time.", "Unhealthy: indoor PE, no outdoor assembly.", "Very unhealthy and above: all indoors, windows closed, purifiers on."),
      "A simple, shared rule protects children without daily debate.",
      lambda c: c.p.audience in ("school", "community") or c.p.has_school_age),
    # ---------------- health ----------------
    A("sensitive_action_plan", "Agree an action plan with your doctor", "health", "free", "easy", "high", "strong",
      ("Ask your doctor what to do on smoggy days.", "Keep prescribed medicines easy to reach.", "Write the plan where everyone can see it."),
      "People with asthma, lung or heart conditions, older adults and pregnant people are affected earlier.",
      lambda c: c.vulnerable and c.smoggy, prio=4),
    A("know_warning_signs", "Know when to seek medical care", "health", "free", "easy", "high", "strong",
      ("Get urgent help for trouble breathing, chest pain, fainting, blue lips or a wheeze that medicine does not relieve.", "In children, watch for fast breathing or struggling to feed."),
      "Smog can trigger serious episodes; early care matters.", lambda c: c.smoggy, prio=5),
]
BY_ID = {a.id: a for a in ACTIONS}
_ORDER = ["health", "cooking_heating", "routine", "indoor", "mobility", "community"]
_CAP = {"health": 2, "cooking_heating": 3, "routine": 4, "indoor": 5, "mobility": 3, "community": 4}
_I, _E = {"high": 3, "medium": 2, "low": 1}, {"strong": 2, "moderate": 1, "limited": 0}


def select(ctx: Ctx) -> list[Action]:
    pool = []
    for a in ACTIONS:
        if ctx.p.audience not in a.audiences or not a.when(ctx):
            continue
        if ctx.p.budget == "low" and a.cost == "high":
            continue
        score = _I[a.impact] * 2 + _E[a.evidence] + a.prio - (1 if ctx.p.budget == "low" and a.cost == "medium" else 0)
        pool.append((score, a))
    out: list[Action] = []
    for g in _ORDER:
        grp = sorted((x for x in pool if x[1].group == g), key=lambda x: -x[0])
        out += [a for _, a in grp[: _CAP[g]]]
    return out
