from decimal import Decimal
from schemas.core_crm import CalendarNewLead
from typing import Annotated, Literal
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

Currency = Literal["USD", "MXN"]
Status = Literal["AVAILABLE", "ON_HOLD", "SOLD"]
Kind = Literal["HOUSE", "CONDO", "LAND", "OTHER"]
Price = Annotated[int, Field(strict=True, gt=0, le=99999999999999)]
State = Annotated[str, Field(min_length=1, max_length=80)]
City = Annotated[str, Field(min_length=1, max_length=100)]
Name = Annotated[str, Field(min_length=1, max_length=140)]
Title = Annotated[str, Field(min_length=1, max_length=160)]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Development(Input):
    name: Name
    state: State
    city: City


class Patch(Input):
    version: int = Field(strict=True, ge=1)
    archived: bool = False
    state: State | None = None
    city: City | None = None


class DevelopmentPatch(Patch):
    name: Name | None = None


class Features(Input):
    development_id: int | None = Field(None, gt=0, strict=True)
    unit_code: str | None = Field(None, min_length=1, max_length=40)
    area_m2: Decimal | None = Field(None, gt=0, max_digits=12, decimal_places=2)
    bedrooms: int | None = Field(None, ge=0, le=999, strict=True)
    bathrooms: Decimal | None = Field(None, ge=0, max_digits=4, decimal_places=1)

    @field_validator("unit_code")
    @classmethod
    def normalize_code(cls, v):
        if v and len(v.upper()) > 40:
            raise ValueError("Invalid code")
        return v.upper() if v else None


class Unit(Features):
    title: Title
    state: State
    city: City
    kind: Kind
    price_minor: Price
    currency: Currency
    status: Status = "AVAILABLE"

    @model_validator(mode="after")
    def paired(self):
        if bool(self.development_id) != bool(self.unit_code):
            raise ValueError("Specify both development and unit code or neither")
        return self


class UnitPatch(Patch, Features):
    title: Title | None = None
    kind: Kind | None = None
    price_minor: Price | None = None
    currency: Currency | None = None
    status: Status | None = None
    reason: str | None = Field(None, min_length=1, max_length=200)


class Interest(Input):
    new_lead: CalendarNewLead | None = None
    lead_id: int | None = Field(None, gt=0, strict=True)
    customer_id: int | None = Field(None, gt=0, strict=True)

    @model_validator(mode="after")
    def one_contact(self):
        if sum(x is not None for x in (self.lead_id, self.customer_id, self.new_lead)) != 1:
            raise ValueError("Choose one contact")
        return self


class Progress(Input):
    version: int = Field(gt=0, strict=True)
    stage: Literal["INTEREST", "OFFER", "NEGOTIATION", "WON", "LOST"]
    price_minor: Price | None = None
    currency: Currency | None = None

    @model_validator(mode="after")
    def validate_price(self):
        if (self.stage == "WON") != bool(self.price_minor) or bool(
            self.currency
        ) != bool(self.price_minor):
            raise ValueError("Only a won sale requires a closing price and currency")
        return self


class Referral(Input):
    partner: str = Field(min_length=1, max_length=120)
    reference: str = Field(min_length=1, max_length=120)
    rate_bps: int = Field(strict=True, ge=0, le=10000)
    share_bps: int = Field(strict=True, ge=0, le=10000)
    version: int = Field(strict=True, ge=0)


class Receipt(Input):
    version: int = Field(strict=True, gt=0)
    received_minor: Price
    currency: Currency
    receipt: str = Field(min_length=1, max_length=120)


class Followup(Input):
    crm_local: bool = Field(False, strict=True)
    version: int = Field(strict=True, gt=0)
    mode: Literal["PLAN", "DONE", "ASSIGN"]
    owner_user_id: int | None = Field(None, strict=True, gt=0)
    action: str | None = Field(None, min_length=1, max_length=240)
    due_at: str | None = Field(None, min_length=10, max_length=40)
    result: str | None = Field(None, min_length=1, max_length=300)

    @model_validator(mode="after")
    def validate_action(self):
        if bool(self.action) != bool(self.due_at):
            raise ValueError("Provide both action and date")
        if (self.mode == "ASSIGN") != bool(self.owner_user_id) or (
            self.mode == "ASSIGN" and self.action
        ):
            raise ValueError("Choose an assignee separately")
        if (self.mode == "DONE") != bool(self.result) or (
            self.mode == "PLAN" and not self.action
        ):
            raise ValueError("Invalid follow-up")
        return self
