from django.db import models


class CommentType(models.TextChoices):
    PUBLIC = "public", "Public"
    INTERNAL = "internal", "Internal Note"
    ON_BEHALF = "on_behalf", "On Behalf"
    RESOLUTION = "resolution", "Resolution Summary"
    STACKTRACE = "stacktrace", "Stacktrace"
