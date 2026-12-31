"""Test helpers for selecting signed actions on pages with multiple forms."""

import re


def form_token(html, action):
    form = next((form for form in re.findall(r"<form\b.*?</form>", html, re.S)
                 if f'action="{action}"' in form), None)
    if not form:
        raise AssertionError(f"No rendered form for {action}")
    return re.search(r'name="submission_token"\s+value="([^"]+)"', form).group(1)
