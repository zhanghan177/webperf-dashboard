"""Pydantic models for request validation and response shaping."""
from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field


class Event(BaseModel):
    """Inbound SDK event (POST /events). Matches the Kafka event value contract."""

    site_id: str = Field(..., min_length=1)
    page_url: str = Field(..., min_length=1)
    lcp_ms: int = Field(..., ge=0)
    timestamp: int = Field(..., description="Epoch seconds.")
    session_id: str = Field(..., min_length=1)


class ConfigResponse(BaseModel):
    sampling_rate: float
    experiments: list[dict] = Field(default_factory=list)


class PageRow(BaseModel):
    page_url: str
    event_count: int
    p75_lcp_ms: float | None = None
    last_seen: datetime


class TrendPoint(BaseModel):
    bucket_ts: datetime
    p75_lcp_ms: float
    event_count: int
