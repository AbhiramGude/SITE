"""Standard metadata wrapper attached to every tracked parameter in SiteScope v2."""

from __future__ import annotations

from datetime import date as dt_date
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

OwnerType = Literal[
    "0.Base",
    "1.Urban",
    "2.Market",
    "3.Physical",
    "4.Byelaws",
    "5.Bridge",
    "6.Decision",
]
EpistemicStatus = Literal["Known", "Uncertain"]
ControlStatus = Literal["Controllable", "External"]
ConfidenceLevel = Literal["High", "Medium", "Low"]


def today_iso() -> str:
    """Return today's date in ISO YYYY-MM-DD format."""
    return dt_date.today().isoformat()


class TrackedParam(BaseModel):
    """Standard metadata envelope for every site analysis parameter."""

    parameter_id: str = Field(..., min_length=1)
    owner: OwnerType
    value: Any
    unit: str | None = None
    epistemic_status: EpistemicStatus
    control_status: ControlStatus
    confidence: ConfidenceLevel
    source: str = Field(..., min_length=1)
    date: str = Field(default_factory=today_iso)

    @field_validator("date")
    @classmethod
    def _validate_iso_date(cls, value: str) -> str:
        # Enforce strict YYYY-MM-DD ISO calendar dates.
        dt_date.fromisoformat(value)
        if len(value) != 10:
            raise ValueError("date must be formatted as YYYY-MM-DD")
        return value
