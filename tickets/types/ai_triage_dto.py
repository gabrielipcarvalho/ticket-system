"""
Pydantic DTOs for the AI Triage adapter.

Pure data types — no Django imports. Framework-agnostic.
These define the contract between the AI triage adapter and its callers.
"""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field


class AiTriageInput(BaseModel):
    """Input for the AI triage adapter's analyze() method."""

    ticket_id: UUID
    title: str
    description: str
    pathway: str
    impact_scope: str = "single_user"
    organization_context: str = ""


class SuggestedClassification(BaseModel):
    """AI's suggested category/subcategory/urgency with confidence."""

    model_config = {"frozen": True}

    category: str
    subcategory: str
    urgency: str
    confidence: float = Field(..., ge=0.0, le=1.0)


class FollowUpQuestion(BaseModel):
    """A gap the AI detected and the question it recommends asking."""

    model_config = {"frozen": True}

    gap: str
    question: str


class AiTriageResult(BaseModel):
    """Output of the AI triage adapter's analyze() method."""

    model_config = {"frozen": True}

    version: str = "1.0"
    model: str = ""
    analyzed_at: datetime
    classification: SuggestedClassification
    reasoning: str = ""
    follow_up_questions: list[FollowUpQuestion] = Field(default_factory=list)
    triage_summary: str = ""
    metadata: dict | None = None
