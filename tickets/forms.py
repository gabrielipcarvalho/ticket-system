from django import forms

from tickets.constants.impact_scope import IMPACT_SCOPE_CHOICES


class TicketIntakeForm(forms.Form):
    """
    Thin Django form for ticket intake.

    This form provides HTML structure and CSRF token ONLY.
    All validation (min_length, max_length, strip) is done by
    CreateTicketInput DTO — the Django form does NOT enforce these.
    """
    title = forms.CharField()
    description = forms.CharField(widget=forms.Textarea)
    affected_person = forms.CharField(max_length=500)
    desired_outcome = forms.CharField(widget=forms.Textarea)
    already_tried = forms.CharField(widget=forms.Textarea)
    impact_scope = forms.ChoiceField(choices=IMPACT_SCOPE_CHOICES)
    source_url = forms.CharField(max_length=2048, required=False)
    participant_emails = forms.CharField(required=False)
    service_line = forms.CharField(required=False, widget=forms.HiddenInput)
    on_behalf_org_id = forms.UUIDField(required=False)
