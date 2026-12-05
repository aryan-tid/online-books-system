"""Forms for personal reading goals."""

from __future__ import annotations

from django import forms

from apps.core.validators import validate_reading_goal


class ReadingGoalForm(forms.Form):
    """Validate annual reading goal updates (1 to 365 books per year)."""

    annual_reading_goal = forms.IntegerField(
        min_value=1,
        max_value=365,
        label="Annual Goal",
        widget=forms.NumberInput(
            attrs={
                "id": "annual-goal-input",
                "class": "form-control goal-number-input",
                "min": 1,
                "max": 365,
                "inputmode": "numeric",
                "required": True,
            }
        ),
        error_messages={
            "required": "Please enter an annual reading goal.",
            "invalid": "Annual reading goal must be a whole number.",
            "min_value": "Annual reading goal must be at least 1 book.",
            "max_value": "Annual reading goal cannot exceed 365 books.",
        },
    )

    def clean_annual_reading_goal(self) -> int:
        return validate_reading_goal(self.cleaned_data["annual_reading_goal"])
