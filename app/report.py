"""Markdown export: a plan a family can stick on the fridge or a community can circulate."""
from __future__ import annotations

from .schemas import PlanResult

_GROUPS = [("health", "Health and safety"), ("cooking_heating", "Cooking and heating"), ("routine", "Daily routine"),
           ("indoor", "Cleaner air at home"), ("mobility", "Getting around"), ("community", "Community actions")]


def _l(s: str) -> str:
    return " ".join(s.split())


def to_markdown(r: PlanResult) -> str:
    c, i = r.conditions, r.impact
    o = [f"# ClearAir plan: {_l(c.place)}", "", f"> {_l(r.disclaimer)}", "", f"**{_l(r.headline)}**", "", _l(r.summary), "",
         f"- Right now: {c.now.pm25:g} \u00b5g/m\u00b3 PM2.5, AQI {c.now.aqi} ({_l(c.category_label)})",
         f"- Cleanest window: {c.best.start_label}\u2013{c.best.end_label} (about {c.best.avg_pm25:g} \u00b5g/m\u00b3)",
         f"- Worst window: {c.worst.start_label}\u2013{c.worst.end_label} (about {c.worst.avg_pm25:g} \u00b5g/m\u00b3)",
         f"- Data: {_l(c.note)}", "", "## Today's routine", ""]
    o += [f"- **{_l(s.block)}**: {_l(s.activity)} *({_l(s.why)})*" for s in r.schedule] + [""]
    for key, title in _GROUPS:
        acts = [a for a in r.actions if a.category == key]
        if not acts:
            continue
        o += [f"## {title}", ""]
        for a in acts:
            o += [f"### {_l(a.title)}", f"*Cost: {a.cost} | Effort: {a.effort} | Impact: {a.impact} | Evidence: {a.evidence}*", ""]
            o += [f"- {_l(h)}" for h in a.how]
            o += ["", _l(a.why)]
            if a.benefit:
                o += ["", f"**What it changes:** {_l(a.benefit)}"]
            if a.note:
                o += ["", f"**For you:** {_l(a.note)}"]
            if a.caution:
                o += ["", f"**Careful:** {_l(a.caution)}"]
            o.append("")
    if i.levers:
        o += ["## What this plan changes", "",
              f"Estimated PM2.5 you breathe over a typical day: **{i.baseline_avg:g} \u2192 {i.plan_avg:g} \u00b5g/m\u00b3** "
              f"(about {i.reduction_pct:g}% lower; range {i.reduction_low:g} to {i.reduction_high:g}%).", ""]
        o += [f"- {_l(lv.label)}: about {lv.benefit_ugm3:g} \u00b5g/m\u00b3 lower" for lv in i.levers]
        o += ["", "Assumptions:", ""] + [f"- {_l(a)}" for a in i.assumptions] + [""]
    if r.audience in ("school", "community"):
        comm = [a for a in r.actions if a.category in ("community", "health")]
        o += ["## Community checklist", ""] + [f"- [ ] {_l(a.title)}" for a in comm] + [""]
    if r.sensitive_note:
        o += ["## For children, older adults and people with heart or lung conditions", "", _l(r.sensitive_note), ""]
    o += ["## When to get medical help", "", _l(r.health_notice), ""]
    return "\n".join(o)
