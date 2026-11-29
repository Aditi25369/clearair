"""API contracts. Requests reject unknown fields and bound every value."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

DISCLAIMER = (
    "ClearAir offers general wellbeing and sustainability information, not medical advice. "
    "Air data is modelled and may differ from your street. If you or someone in your care has "
    "trouble breathing, chest pain or fainting, get medical help straight away."
)
Language = Literal["English", "Hindi", "Kannada", "Marathi", "Tamil", "Telugu", "Bengali", "Gujarati"]
Sample = Literal["delhi_winter", "bengaluru_winter", "clean_day"]
Cost = Literal["free", "low", "medium", "high"]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


# ---------- inputs ----------
class PlaceIn(Strict):
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)
    name: str = Field(default="", max_length=80)


class Profile(Strict):
    audience: Literal["family", "school", "community"] = "family"
    has_young_children: bool = False
    has_school_age: bool = False
    has_elderly: bool = False
    has_sensitive_health: bool = False  # coarse flag: asthma, COPD, heart condition, pregnancy
    home_tightness: Literal["tight", "average", "leaky"] = "average"
    ventilation_habit: Literal["open_all_day", "open_morning", "mostly_closed"] = "open_all_day"
    cooking: Literal["lpg_png", "induction_electric", "biomass", "kerosene", "other"] = "lpg_png"
    heating: Literal["none", "electric", "gas", "wood_coal", "other"] = "none"
    commute: Literal["walk", "cycle", "two_wheeler", "car", "bus_metro", "wfh"] = "two_wheeler"
    commute_km: float = Field(default=8, ge=0, le=100)
    can_wfh: bool = False
    outdoor_routine: Literal["morning", "evening", "none"] = "morning"
    has_purifier: bool = False
    budget: Literal["low", "medium", "high"] = "low"


class PlanRequest(Strict):
    place: PlaceIn | None = None
    sample: Sample | None = None
    manual_aqi: int | None = Field(default=None, ge=0, le=999)
    manual_pm25: float | None = Field(default=None, ge=0, le=1500)
    profile: Profile = Field(default_factory=Profile)
    language: Language = "English"
    use_ai: bool = True

    @model_validator(mode="after")
    def _has_location(self) -> "PlanRequest":
        if not (self.place or self.sample):
            raise ValueError("Choose a place or a sample scenario.")
        return self


class AskRequest(PlanRequest):
    question: str = Field(min_length=3, max_length=400)


class ConditionsRequest(Strict):
    place: PlaceIn | None = None
    sample: Sample | None = None
    manual_aqi: int | None = Field(default=None, ge=0, le=999)
    manual_pm25: float | None = Field(default=None, ge=0, le=1500)

    @model_validator(mode="after")
    def _has_location(self) -> "ConditionsRequest":
        if not (self.place or self.sample):
            raise ValueError("Choose a place or a sample scenario.")
        return self


# ---------- outputs ----------
class HourPoint(Strict):
    hour: int
    label: str
    pm25: float
    aqi: int
    category: str


class Window(Strict):
    start_label: str
    end_label: str
    start_hour: int
    avg_pm25: float
    aqi: int
    category: str


class Conditions(Strict):
    place: str
    lat: float | None = None
    lon: float | None = None
    source: Literal["open-meteo", "sample", "manual"]
    note: str
    now: HourPoint
    hours: list[HourPoint]
    best: Window
    worst: Window
    day_avg_pm25: float
    category: str
    category_label: str
    everyone: str
    sensitive: str
    who_multiple: float
    india_multiple: float


class GeoResult(Strict):
    label: str
    lat: float
    lon: float


class ScheduleItem(Strict):
    block: str = Field(max_length=60)
    activity: str = Field(max_length=500)
    why: str = Field(max_length=500)
    action_ids: list[str] = Field(default_factory=list, max_length=6)


class ActionOut(Strict):
    id: str
    title: str
    category: str
    cost: Cost
    effort: str
    impact: str
    evidence: str
    how: list[str]
    why: str
    caution: str = ""
    note: str = ""
    benefit: str = ""


class Lever(Strict):
    action_id: str
    label: str
    benefit_ugm3: float
    share_pct: float


class CommuteOption(Strict):
    mode: str
    label: str
    co2_kg_month: float
    saving_kg_month: float


class Impact(Strict):
    baseline_avg: float
    plan_avg: float
    reduction_pct: float
    reduction_low: float
    reduction_high: float
    baseline_vs_who: float
    plan_vs_who: float
    best_free_label: str
    levers: list[Lever]
    assumptions: list[str]
    commute: list[CommuteOption]
    commute_current: str


class PlanResult(Strict):
    conditions: Conditions
    audience: str
    headline: str
    summary: str
    schedule: list[ScheduleItem]
    actions: list[ActionOut]
    impact: Impact
    kid_friendly: str
    sensitive_note: str
    health_notice: str
    warnings: list[str]
    mode: Literal["ai+rules", "rules-only"]
    language: str
    disclaimer: str = DISCLAIMER


class AskResult(Strict):
    answer: str
    actions: list[ActionOut]
    follow_ups: list[str]
    emergency: bool = False
    mode: Literal["ai+rules", "rules-only"]
    warnings: list[str]
    disclaimer: str = DISCLAIMER


# ---------- model-facing (validated, never trusted) ----------
class LLMScheduleItem(BaseModel):
    block: str = ""
    activity: str = ""
    why: str = ""
    action_ids: list[str] = Field(default_factory=list)


class LLMPriority(BaseModel):
    action_id: str = ""
    note: str = ""


class LLMPlan(BaseModel):
    headline: str = ""
    summary: str = ""
    schedule: list[LLMScheduleItem] = Field(default_factory=list)
    priorities: list[LLMPriority] = Field(default_factory=list)
    kid_friendly: str = ""
    sensitive_note: str = ""


class LLMAsk(BaseModel):
    answer: str = ""
    used_action_ids: list[str] = Field(default_factory=list)
    follow_ups: list[str] = Field(default_factory=list)
