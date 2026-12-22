import uuid
from datetime import date, datetime, timezone
from typing import Literal, Annotated

from pydantic import BaseModel, ConfigDict, Field, PlainSerializer, field_validator

from .models import ALL_ROLES
from .timeutil import to_utc_naive


def _iso_utc(d: datetime) -> str:
    return d.replace(tzinfo=timezone.utc).isoformat().replace("+00:00", "Z")


# Stored as naive UTC; sent to the browser with a Z so it shows in local (India) time.
UTCDateTime = Annotated[datetime, PlainSerializer(_iso_utc, return_type=str)]


class Model(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# ---- Auth and users ----

class LoginIn(BaseModel):
    login: str
    password: str


class UserOut(Model):
    id: uuid.UUID
    name: str
    login: str
    phone: str | None
    roles: list[str]
    team_leader_id: uuid.UUID | None
    active: bool
    last_login_at: UTCDateTime | None = None


class MeOut(UserOut):
    company_name: str


def _check_roles(v: list[str]) -> list[str]:
    bad = [r for r in v if r not in ALL_ROLES]
    if bad:
        raise ValueError(f"Unknown role: {', '.join(bad)}")
    if not v:
        raise ValueError("Choose at least one role.")
    return sorted(set(v))


class UserCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    login: str = Field(min_length=3, max_length=200)
    phone: str | None = None
    password: str = Field(min_length=8)
    roles: list[str]
    team_leader_id: uuid.UUID | None = None

    _roles = field_validator("roles")(_check_roles)


class UserUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    phone: str | None = None
    roles: list[str] | None = None
    team_leader_id: uuid.UUID | None = None
    clear_team_leader: bool = False
    active: bool | None = None

    @field_validator("roles")
    @classmethod
    def _r(cls, v):
        return _check_roles(v) if v is not None else v


class PasswordIn(BaseModel):
    password: str = Field(min_length=8)


# ---- Projects and settings ----

class ProjectIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    location: str | None = None
    active: bool = True


class ProjectOut(Model):
    id: uuid.UUID
    name: str
    location: str | None
    active: bool


class StageOut(Model):
    key: str
    name: str
    position: int
    kind: str
    probability: int
    sales_only: bool


class OutcomeOut(Model):
    key: str
    name: str
    needs_followup: bool
    active: bool


class UserBrief(Model):
    id: uuid.UUID
    name: str
    roles: list[str]
    active: bool
    team_leader_id: uuid.UUID | None


class MetaOut(BaseModel):
    stages: list[StageOut]
    outcomes: list[OutcomeOut]
    projects: list[ProjectOut]
    users: list[UserBrief]
    lost_reasons: list[str]
    allowed_stages: list[str]
    mask_phones_for_telecallers: bool = False


# ---- Leads ----

# When the customer plans to buy, as told on a call.
Timeline = Literal["0-3m", "3-6m", "6m+", "unsure"]


class LeadRow(BaseModel):
    id: uuid.UUID
    name: str
    phone: str
    project: str | None
    source: str | None
    stage: str
    owner: str | None
    sales_owner: str | None
    attempt_count: int
    next_followup_at: UTCDateTime | None
    last_activity_at: UTCDateTime
    created_at: UTCDateTime
    score: int = 0


class LeadList(BaseModel):
    items: list[LeadRow]
    total: int
    page: int
    page_size: int
    counts: dict[str, int]


class LeadCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    phone: str
    alt_phone: str | None = None
    email: str | None = None
    city: str | None = None
    budget: str | None = None
    project_id: uuid.UUID | None = None
    source: str | None = None
    campaign: str | None = None
    remarks: str | None = None
    owner_id: uuid.UUID | None = None


class LeadUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    phone: str | None = None
    alt_phone: str | None = None
    email: str | None = None
    city: str | None = None
    budget: str | None = None
    project_id: uuid.UUID | None = None
    source: str | None = None
    campaign: str | None = None
    remarks: str | None = None
    buying_timeline: Timeline | None = None
    decision_maker: bool | None = None
    unit: str | None = Field(default=None, max_length=100)
    deal_value: int | None = Field(default=None, ge=0, le=10**12)


class EventOut(BaseModel):
    id: uuid.UUID
    at: UTCDateTime
    kind: str
    actor: str | None
    data: dict


class FollowUpOut(BaseModel):
    id: uuid.UUID
    lead_id: uuid.UUID
    lead_name: str
    lead_stage: str
    assignee: str | None
    due_at: UTCDateTime
    action: str
    status: str


class LeadDetail(BaseModel):
    id: uuid.UUID
    name: str
    phone: str
    phone_masked: bool
    alt_phone: str | None
    email: str | None
    city: str | None
    budget: str | None
    project_id: uuid.UUID | None
    project: str | None
    source: str | None
    campaign: str | None
    remarks: str | None
    stage: str
    lost_reason: str | None
    owner_id: uuid.UUID | None
    owner: str | None
    sales_owner_id: uuid.UUID | None
    sales_owner: str | None
    attempt_count: int
    next_followup_at: UTCDateTime | None
    last_activity_at: UTCDateTime
    stage_changed_at: UTCDateTime
    created_at: UTCDateTime
    events: list[EventOut]
    followups: list[FollowUpOut]
    can_reassign: bool
    allowed_stages: list[str]
    score: int = 0
    score_reasons: list[str] = []
    buying_timeline: str | None = None
    decision_maker: bool | None = None
    assigned_at: UTCDateTime | None = None
    first_called_at: UTCDateTime | None = None
    unit: str | None = None
    deal_value: int | None = None
    visits: list["VisitOut"] = []
    booking: "BookingOut | None" = None


class VisitOut(BaseModel):
    id: uuid.UUID
    lead_id: uuid.UUID
    lead_name: str
    lead_phone: str
    lead_stage: str
    project: str | None
    scheduled_at: UTCDateTime
    status: str
    sales_owner_id: uuid.UUID | None
    sales_owner: str | None
    booked_by: str | None
    feedback: str | None
    cancel_reason: str | None


class BookingOut(BaseModel):
    id: uuid.UUID
    unit: str
    deal_value: int
    booking_date: date
    sales_owner: str | None
    telecaller: str | None
    status: str
    cancel_reason: str | None


class StageIn(BaseModel):
    stage: str
    lost_reason: str | None = None
    # What some stages need: a visit to schedule, visit feedback, the quoted unit and price, the booking.
    visit_at: datetime | None = None
    sales_owner_id: uuid.UUID | None = None
    visit_feedback: str | None = Field(default=None, max_length=2000)
    unit: str | None = Field(default=None, max_length=100)
    deal_value: int | None = Field(default=None, ge=0, le=10**12)
    booking_date: date | None = None

    _t = field_validator("visit_at")(lambda v: to_utc_naive(v) if isinstance(v, datetime) else v)


class VisitIn(BaseModel):
    at: datetime
    sales_owner_id: uuid.UUID

    _t = field_validator("at")(lambda v: to_utc_naive(v) if isinstance(v, datetime) else v)


class VisitAction(BaseModel):
    feedback: str = Field(default="", max_length=2000)
    reason: str = Field(default="", max_length=200)
    at: datetime | None = None

    _t = field_validator("at")(lambda v: to_utc_naive(v) if isinstance(v, datetime) else v)


def _utc_opt(v):
    return to_utc_naive(v) if isinstance(v, datetime) else v


class OutcomeIn(BaseModel):
    outcome: str
    note: str = ""
    followup_at: datetime | None = None
    followup_action: str | None = None
    visit_at: datetime | None = None
    sales_owner_id: uuid.UUID | None = None
    lost_reason: str | None = None
    # Signals for the buying intent score, as the customer said them on the call.
    budget: str | None = Field(default=None, max_length=100)
    buying_timeline: Timeline | None = None
    decision_maker: bool | None = None

    _t = field_validator("followup_at", "visit_at")(_utc_opt)


class NoteIn(BaseModel):
    text: str = Field(min_length=1, max_length=4000)


class FollowUpIn(BaseModel):
    due_at: datetime
    action: str = Field(default="Follow up", max_length=300)

    _t = field_validator("due_at")(_utc_opt)


class ReassignIn(BaseModel):
    lead_ids: list[uuid.UUID] = Field(min_length=1, max_length=2000)
    owner_id: uuid.UUID | None = None
    sales_owner_id: uuid.UUID | None = None
    unassign: bool = False


# ---- Import ----

class ImportPreview(BaseModel):
    id: uuid.UUID
    filename: str
    row_count: int
    headers: list[str]
    sample: list[list[str]]
    mapping: dict[str, int | None]
    fields: list[dict]


class ImportOptions(BaseModel):
    mapping: dict[str, int | None]
    project_id: uuid.UUID | None = None
    source: str | None = None
    # round_robin, one_person, unassigned
    assign_mode: str = "round_robin"
    user_ids: list[uuid.UUID] = []


class ImportCheck(BaseModel):
    total_rows: int
    ready: int
    existing_updated: int
    returning: int
    duplicates_in_file: int
    invalid: int
    invalid_rows: list[dict]
    unknown_projects: list[str]


class ImportResult(ImportCheck):
    created: int
    assigned: dict[str, int]


LeadDetail.model_rebuild()
