"""
Ticket intake pathway definitions.

Pathways represent the type of request the user is submitting.
They drive form layout and initial triage hints but do NOT
determine urgency — that comes from the category/impact matrix.
"""

from django.db import models


class Pathway(models.TextChoices):
    ISSUE = "issue", "Issue / Something is broken"
    REQUEST = "request", "Request / I need something"
    QUESTION = "question", "Question / How do I...?"
    SUGGESTION = "suggestion", "Suggestion / Feature idea"
