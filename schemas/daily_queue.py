from typing import Optional
from pydantic import BaseModel, Field


class DailyQueueResultRequest(BaseModel):
    note: str = Field(..., min_length=1, max_length=2000)
    channel: str = Field(default="note", max_length=32)
    next_action_at: Optional[str] = None
    next_action_note: Optional[str] = Field(default=None, max_length=2000)
    stage: Optional[str] = None
    lost_reason: Optional[str] = Field(default=None, max_length=160)
    interaction_id: Optional[int] = None


class DailyQueueWhatsAppEventRequest(BaseModel):
    event: str = Field(..., min_length=5, max_length=32)
    message: Optional[str] = Field(default=None, max_length=3000)
