"""Builds the personalised plan: deterministic core first, AI wording second, every AI claim checked."""
from __future__ import annotations

import hashlib
import json
import threading
import time

from . import guard, knowledge, prompts
from .aqi import category_key, pm25_to_aqi, severity
from .guard import trim
from .impact import simulate
from .knowledge import Action, make_ctx
from .llm import LLM, LLMUnavailable
from .redact import Redactor
from .schemas import (
    ActionOut,
    Conditions,
    Impact,
    LLMPlan,
    PlanRequest,
    PlanResult,
    Profile,
    ScheduleItem,
)

HEALTH_NOTICE = ("Get urgent medical help for trouble breathing, chest pain, fainting or blue lips. "
                 "ClearAir cannot diagnose or treat. If you have a condition such as asthma, follow your doctor's plan.")
_HEADLINES = {
    "good": "Air is clean today. Enjoy it and keep a few good habits.",
    "moderate": "Air is acceptable today. Sensitive people should take it a little easier.",
    "usg": "Air is unhealthy for sensitive groups. A few smart changes will help.",
    "unhealthy": "Air is unhealthy today. Plan your day around the cleaner hours.",
    "very_unhealthy": "Very unhealthy air today. Keep activity indoors and clean the air at home.",
    "hazardous": "Hazardous smog today. Treat today as an indoor day.",
}


class TTLCache:
    def __init__(self, ttl: float, size: int) -> None:
        self.ttl, self.size, self._d, self._lock = ttl, size, {}, threading.Lock()

    def get(self, key: str):
        with self._lock:
            hit = self._d.get(key)
            return hit[1] if hit and time.monotonic() - hit[0] < self.ttl else None

    def set(self, key: str, value) -> None:
        with self._lock:
            if len(self._d) >= self.size:
                self._d.clear()
            self._d[key] = (time.monotonic(), value)


_AI_CACHE = TTLCache(1800, 200)  # identical facts + language reuse one model answer


def avg_category(cond: Conditions) -> str:
    return category_key(pm25_to_aqi(cond.day_avg_pm25))


def make_context(p: Profile, cond: Conditions) -> knowledge.Ctx:
    return make_ctx(p, cond.now.category, avg_category(cond), cond.worst.category, cond.best.category)


def household(p: Profile) -> list[str]:
    out = [f"audience: {p.audience}"]
    for flag, text in ((p.has_young_children, "young children"), (p.has_school_age, "school-age children"),
                       (p.has_elderly, "older adults"), (p.has_sensitive_health, "someone with a heart or lung condition, or pregnancy")):
        if flag:
            out.append(text)
    return out


def _benefits(impact: Impact) -> dict[str, str]:
    out = {lv.action_id: f"Lowers the PM2.5 you breathe by about {lv.benefit_ugm3:g} \u00b5g/m\u00b3 over a typical day "
                         f"(about {lv.share_pct:g}% of this plan's total improvement)." for lv in impact.levers}
    alts = [o for o in impact.commute if o.saving_kg_month > 0]
    if alts:
        best = max(alts, key=lambda o: o.saving_kg_month)
        out["transit_or_carpool"] = (f"Switching to {best.label.lower()} would cut about {best.saving_kg_month:g} kg of CO2 a month "
                                     "from your commute, and fewer tailpipe emissions on your street.")
    return out


def _summary(cond: Conditions, impact: Impact, smoggy: bool) -> str:
    n = cond.now
    s = (f"Right now PM2.5 in {cond.place} is {n.pm25:g} \u00b5g/m\u00b3 (AQI {n.aqi}, {cond.category_label}). "
         f"Today's average is about {cond.day_avg_pm25:g} \u00b5g/m\u00b3, {cond.who_multiple:g} times the WHO daily guideline. {cond.everyone}")
    if smoggy and impact.reduction_pct > 0:
        s += (f" Following this plan could lower the PM2.5 you breathe by roughly {impact.reduction_pct:g}% "
              f"(range {impact.reduction_low:g} to {impact.reduction_high:g}%).")
    return s


def _schedule(cond: Conditions, ctx: knowledge.Ctx, impact: Impact, ids: set[str]) -> list[ScheduleItem]:
    best, worst = cond.best, cond.worst
    rng = lambda w: f"{w.start_label}\u2013{w.end_label}"  # noqa: E731
    items: list[ScheduleItem] = []

    def add(block: str, activity: str, why: str, *aids: str) -> None:
        items.append(ScheduleItem(block=block, activity=activity, why=why, action_ids=[a for a in aids if a in ids]))

    if ctx.now_sev >= 3:
        add("Right now", "Keep windows closed, run your purifier or filter box, and keep children indoors.",
            f"The air right now is {cond.category_label.lower()}.", "windows_closed_smog", "use_purifier_well", "diy_air_box")
    elif ctx.now_sev == 2:
        add("Right now", "Keep outdoor effort light. Sensitive people should stay in.", "Fine particles are above the healthy range.", "morning_forecast_habit")
    else:
        add("Right now", "Normal activity is fine.", "Air is in a healthy range right now.", "morning_forecast_habit")
    if ctx.smoggy:
        add("Morning 06:00\u201309:00", "Keep windows shut. Wear a well-fitted N95 if you must go out. Skip outdoor workouts.",
            "Smog often sits close to the ground in the early hours.", "n95_outdoors", "indoor_exercise", "windows_closed_smog")
        if ctx.best_sev <= 2:
            add(f"Cleanest window {rng(best)}", f"Best time for outdoor play, exercise and errands, and to air each room for 10 to 20 minutes. "
                f"On a school or work day your cleanest free hour is {impact.best_free_label}.",
                f"Air is cleanest then (about {best.avg_pm25:g} \u00b5g/m\u00b3).", "shift_outdoor_activity", "smart_ventilation")
        else:
            add(f"Cleanest window {rng(best)}", "Even the cleanest hours are unhealthy. Do not air the home; keep exercise indoors.",
                f"Best case is still about {best.avg_pm25:g} \u00b5g/m\u00b3.", "windows_closed_smog", "indoor_exercise")
        if ctx.p.commute != "wfh":
            add("Commute", "Share a ride or take the metro or bus, avoid idling, and wear an N95 on a two-wheeler or on foot.",
                "Commute time is often your highest-exposure time.", "transit_or_carpool", "n95_outdoors", "no_idling", "wfh_worst_days")
        add(f"Worst window {rng(worst)}", "Stay indoors with windows closed. Cook with the exhaust on; no incense or mosquito coils.",
            f"Air peaks then (about {worst.avg_pm25:g} \u00b5g/m\u00b3).", "cook_with_ventilation", "no_indoor_smoke")
        add("Night from 22:00", "Run the purifier or filter box in the bedroom with the door closed. If you use a fuel heater, keep a CO alarm and never sleep with it on in a closed room.",
            "You breathe the same air for 8 hours.", "use_purifier_well", "diy_air_box", "heating_safety")
    else:
        add("Through the day", "Enjoy outdoor time. Keep up clean habits: no burning, share rides, switch engines off when waiting.",
            "Good air days are the time to build habits.", "no_open_burning", "transit_or_carpool", "no_idling")
        add("Evening", "A good time for a family walk.", "Air stays in a healthy range.", "walk_short_trips")
    return items


def _kid(ctx: knowledge.Ctx) -> str:
    if ctx.now_sev >= 2 or ctx.avg_sev >= 2:
        return ("Smog is made of tiny bits of dust and smoke that are too small to see. They can get deep into our lungs. "
                "On smoggy days we play inside, keep windows shut and use a filter, so our lungs stay happy. "
                "When the air is cleaner we can go out for a short play.")
    return "The air is clean today, so it is a great day to play outside. Tiny dust and smoke are low right now."


def _sensitive(ctx: knowledge.Ctx, cond: Conditions) -> str:
    if not ctx.vulnerable:
        return ""
    return f"{cond.sensitive} Follow your doctor's advice, keep prescribed medicines within reach, and seek care early if symptoms start."


def _facts(cond: Conditions, p: Profile, impact: Impact, chosen: list[Action], benefits: dict[str, str]) -> dict:
    return {
        "place": trim(Redactor().redact(cond.place), 80),
        "now": {"pm25": cond.now.pm25, "aqi": cond.now.aqi, "category": cond.category_label},
        "today_avg_pm25": cond.day_avg_pm25, "times_who_guideline": cond.who_multiple,
        "cleanest_window": {"from": cond.best.start_label, "to": cond.best.end_label, "pm25": cond.best.avg_pm25},
        "worst_window": {"from": cond.worst.start_label, "to": cond.worst.end_label, "pm25": cond.worst.avg_pm25},
        "cleanest_free_hour_on_a_work_or_school_day": impact.best_free_label,
        "impact": {"baseline_avg_pm25": impact.baseline_avg, "plan_avg_pm25": impact.plan_avg,
                   "reduction_pct": impact.reduction_pct, "reduction_range_pct": [impact.reduction_low, impact.reduction_high]},
        "benefits_by_action": benefits,
        "household": household(p),
        "setup": {"home": p.home_tightness, "cooking": p.cooking, "heating": p.heating, "commute": p.commute,
                  "commute_km_one_way": p.commute_km, "budget": p.budget, "has_purifier": p.has_purifier},
        "candidate_actions": [{"id": a.id, "title": a.title, "first_step": a.how[0]} for a in chosen],
    }


def to_out(a: Action, note: str = "", benefit: str = "") -> ActionOut:
    return ActionOut(id=a.id, title=a.title, category=a.group, cost=a.cost, effort=a.effort, impact=a.impact,  # type: ignore[arg-type]
                     evidence=a.evidence, how=list(a.how), why=a.why, caution=a.caution, note=note, benefit=benefit)


def build_plan(req: PlanRequest, cond: Conditions, llm: LLM | None) -> PlanResult:
    p = req.profile
    ctx = make_context(p, cond)
    impact = simulate(p, cond, smoggy=ctx.smoggy, bad=ctx.bad)
    chosen = knowledge.select(ctx)
    ids = {a.id for a in chosen}
    benefits = _benefits(impact)
    eff = max([cond.now.category, avg_category(cond)], key=severity)
    headline, summary = _HEADLINES[eff], _summary(cond, impact, ctx.smoggy)
    schedule, kid, sens = _schedule(cond, ctx, impact, ids), _kid(ctx), _sensitive(ctx, cond)
    notes: dict[str, str] = {}
    order: list[str] = []
    warnings: list[str] = []
    mode = "rules-only"

    if req.use_ai and llm and llm.enabled:
        facts = _facts(cond, p, impact, chosen, benefits)
        body = json.dumps(facts, ensure_ascii=False, sort_keys=True)
        key = hashlib.sha256((body + req.language).encode()).hexdigest()
        plan = _AI_CACHE.get(key)
        try:
            if plan is None:
                tag = f"facts_{prompts.nonce()}"
                plan = llm.generate(prompts.system(prompts.PLAN_SHAPE, tag, req.language), prompts.fence(tag, body), LLMPlan)
                _AI_CACHE.set(key, plan)
            allowed, bad = guard.numbers_in(body), 0

            def ok(*texts: str) -> bool:
                nonlocal bad
                good = guard.numbers_ok(" ".join(texts), allowed)
                bad += 0 if good else 1
                return good

            if plan.headline.strip() and ok(plan.headline):
                headline = trim(plan.headline, 160)
            if plan.summary.strip() and ok(plan.summary):
                summary = trim(plan.summary, 700)
            items = [ScheduleItem(block=trim(i.block, 60), activity=trim(i.activity, 500), why=trim(i.why, 500),
                                  action_ids=[x for x in i.action_ids if x in ids][:6])
                     for i in plan.schedule[:8] if i.block.strip() and i.activity.strip() and ok(i.block, i.activity, i.why)]
            if len(items) >= 3:
                schedule = items
            for pr in plan.priorities[:12]:
                if pr.action_id in ids and pr.note.strip() and ok(pr.note):
                    notes[pr.action_id] = trim(pr.note, 240)
                    order.append(pr.action_id)
            if plan.kid_friendly.strip() and ok(plan.kid_friendly):
                kid = trim(plan.kid_friendly, 500)
            if ctx.vulnerable and plan.sensitive_note.strip() and ok(plan.sensitive_note):
                sens = trim(plan.sensitive_note, 450)
            mode = "ai+rules"
            if bad:
                warnings.append("Some AI wording was replaced with built-in text because it contained numbers that are not in your data.")
        except LLMUnavailable as exc:
            warnings.append(f"AI wording is unavailable right now ({exc}); showing the built-in plan.")
    elif req.use_ai:
        warnings.append("No AI key is configured, so the plan uses built-in wording.")

    if order:
        rank = {i: n for n, i in enumerate(order)}
        chosen = sorted(chosen, key=lambda a: rank.get(a.id, 99))
    if cond.source != "open-meteo":
        warnings.insert(0, cond.note)
    return PlanResult(
        conditions=cond, audience=p.audience, headline=headline, summary=summary, schedule=schedule,
        actions=[to_out(a, notes.get(a.id, ""), benefits.get(a.id, "")) for a in chosen], impact=impact,
        kid_friendly=kid, sensitive_note=sens, health_notice=HEALTH_NOTICE, warnings=warnings[:6],
        mode=mode, language=req.language)  # type: ignore[arg-type]
