from datetime import date
from decimal import Decimal
from typing import Optional

from pydantic import BaseModel, Field


class CommerceItemCreateRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=180)
    item_type: str = Field(default="service", max_length=20)
    unit_price: Decimal = Field(..., ge=Decimal("0"))
    description: Optional[str] = Field(default=None, max_length=2000)
    photo_base64: Optional[str] = Field(default=None, max_length=2_000_000)


class CommerceItemUpdateRequest(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=180)
    item_type: Optional[str] = Field(default=None, max_length=20)
    unit_price: Optional[Decimal] = Field(default=None, ge=Decimal("0"))
    description: Optional[str] = Field(default=None, max_length=2000)
    photo_base64: Optional[str] = Field(default=None, max_length=2_000_000)
    is_active: Optional[bool] = None


class CommerceQuoteLineCreateRequest(BaseModel):
    item_id: Optional[int] = None
    description: Optional[str] = Field(default=None, max_length=255)
    quantity: Decimal = Field(default=Decimal("1"), gt=Decimal("0"))
    unit_price: Optional[Decimal] = Field(default=None, ge=Decimal("0"))


class CommerceQuoteCreateRequest(BaseModel):
    lead_id: Optional[int] = None
    customer_id: Optional[int] = None
    status: str = Field(default="quoted", max_length=20)
    next_action_at: Optional[str] = None
    notes: Optional[str] = Field(default=None, max_length=2500, description="Internal team notes")
    valid_until: Optional[date] = None
    customer_terms: Optional[str] = Field(default=None, max_length=1000, description="Visible in PDF and WhatsApp")
    items: list[CommerceQuoteLineCreateRequest] = Field(..., min_length=1, max_length=100)


class CommerceQuoteUpdateRequest(BaseModel):
    status: Optional[str] = Field(default=None, max_length=20)
    next_action_at: Optional[str] = None
    notes: Optional[str] = Field(default=None, max_length=2500, description="Internal team notes")
    valid_until: Optional[date] = None
    customer_terms: Optional[str] = Field(default=None, max_length=1000, description="Visible in PDF and WhatsApp")


class CommerceQuoteWhatsAppEventRequest(BaseModel):
    event: str = Field(..., min_length=5, max_length=32)
    message: Optional[str] = Field(default=None, max_length=3000)
    template_mode: Optional[str] = Field(default="share", max_length=20)
