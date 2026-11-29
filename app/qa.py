"""Grounded Q&A. Serious-symptom questions are answered with safety guidance and never reach the model."""
from __future__ import annotations

import json
import re

from . import guard, knowledge, prompts
from .guard import trim
from .impact import simulate
from .llm import LLM, LLMUnavailable
from .planner import _benefits, _facts, make_context, to_out
from .redact import Redactor
from .retrieval import BM25
from .schemas import AskRequest, AskResult, Conditions, LLMAsk
from .security import clean_text, detect_injection

_EMERGENCY = re.compile(
    r"(can'?t|cannot|unable to|trouble|difficulty|hard to|struggling to)\s+(breathe|breathing)|short(ness)? of breath|"
    r"chest (pain|tight|pressure)|\bfaint|passed out|blue lips|turning blue|unconscious|seizure|not breathing|choking|"
    r"severe (wheez|asthma)|gasping", re.I)
_SELF_HARM = re.compile(r"suicid|kill myself|end my life|hurt myself|self[- ]?harm", re.I)
EMERGENCY_TEXT = ("This could be serious. Please get medical help now: call your local emergency number (112 in India) or go to "
                  "the nearest hospital. Move to the cleanest indoor air you can while you wait, and stay with the person. "
                  "ClearAir cannot assess symptoms.")
SUPPORT_TEXT = ("I'm really sorry you're feeling this way, and you deserve support right now. Please contact your local emergency "
                "number (112 in India) or reach out to someone you trust, and try not to be alone.")
_FOLLOW = ["When is the best time to go outside today?", "How can I clean the air at home cheaply?", "Is it safe for my children to play outside?"]
_NOT_FOUND = ("I could not find a matching tip in ClearAir's advice library. For health questions, ask a doctor; for local rules or "
              "reports, contact your city's pollution control or municipal helpline.")


def ask(req: AskRequest, cond: Conditions, llm: LLM | None) -> AskResult:
    q = clean_text(req.question)
    if _SELF_HARM.search(q):
        return AskResult(answer=SUPPORT_TEXT, actions=[], follow_ups=[], emergency=True, mode="rules-only", warnings=[])
    if _EMERGENCY.search(q):
        return AskResult(answer=EMERGENCY_TEXT, actions=[], follow_ups=[], emergency=True, mode="rules-only", warnings=[])

    p, warnings = req.profile, []
    ctx = make_context(p, cond)
    library = knowledge.ACTIONS
    bm = BM25([f"{a.title} {' '.join(a.how)} {a.why} {a.group}" for a in library])
    hits = [library[i] for i, _ in bm.search(q, 4)]
    impact = simulate(p, cond, smoggy=ctx.smoggy, bad=ctx.bad)
    benefits = _benefits(impact)
    cands = hits or knowledge.select(ctx)[:5]
    def offline() -> AskResult:  # built at return time so it carries every warning added so far
        return AskResult(
            answer=("Here is the closest advice in ClearAir's library for your question." if hits else _NOT_FOUND),
            actions=[to_out(a, benefit=benefits.get(a.id, "")) for a in hits[:3]], follow_ups=_FOLLOW,
            mode="rules-only", warnings=list(warnings))

    if detect_injection(q):
        warnings.append("Your question contained text that looks like instructions to an AI tool; it was treated as an ordinary question.")
    if not (req.use_ai and llm and llm.enabled):
        if req.use_ai:
            warnings.append("No AI key is configured, so answers come straight from the advice library.")
        return offline()

    facts = _facts(cond, p, impact, cands, benefits)
    facts["question"] = trim(Redactor().redact(q), 400)
    body = json.dumps(facts, ensure_ascii=False, sort_keys=True)
    tag = f"facts_{prompts.nonce()}"
    try:
        out = llm.generate(prompts.system(prompts.ASK_SHAPE, tag, req.language), prompts.fence(tag, body), LLMAsk)
    except LLMUnavailable as exc:
        warnings.append(f"AI is unavailable right now ({exc}); showing the closest library advice instead.")
        return offline()
    allowed = guard.numbers_in(body) | guard.numbers_in(q)
    if not out.answer.strip() or not guard.numbers_ok(out.answer, allowed):
        warnings.append("The AI's answer contained numbers that are not in your data, so the library advice is shown instead.")
        return offline()
    ids = {a.id for a in cands}
    used = [knowledge.BY_ID[i] for i in out.used_action_ids if i in ids and i in knowledge.BY_ID][:4] or cands[:3]
    follow = [trim(f, 160) for f in out.follow_ups[:3] if f.strip() and guard.numbers_ok(f, allowed)] or _FOLLOW
    return AskResult(answer=trim(out.answer, 1500), actions=[to_out(a, benefit=benefits.get(a.id, "")) for a in used],
                     follow_ups=follow, mode="ai+rules", warnings=warnings)
