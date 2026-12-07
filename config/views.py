"""Custom error views."""
from django.shortcuts import render


def ratelimited_view(request, exception=None):
    """Render a user-friendly 429 Too Many Requests page."""
    return render(request, "429.html", status=429)
