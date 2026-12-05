"""Single-use server-side form submission tokens for double-submit & replay protection."""

from __future__ import annotations

import secrets

from django.http import HttpRequest

SESSION_KEY = "_obs_idempotency_tokens"
MAX_TOKENS = 128


def _extract_token(request: HttpRequest) -> str:
    """Read submission token from POST body or X-Submission-Token header."""
    return str(
        request.POST.get("submission_token")
        or request.headers.get("X-Submission-Token")
        or ""
    ).strip()


def issue_submission_token(request: HttpRequest) -> str:
    """Issue and store a single-use submission token in the session (FIFO bounded)."""
    token = secrets.token_urlsafe(24)
    tokens = list(request.session.get(SESSION_KEY, []))
    tokens.append(token)
    if len(tokens) > MAX_TOKENS:
        tokens = tokens[-MAX_TOKENS:]
    request.session[SESSION_KEY] = tokens
    request.session.modified = True
    return token


def is_submission_token_valid(request: HttpRequest) -> bool:
    """Check whether a required single-use form token is present and unused."""
    submitted = _extract_token(request)
    if not submitted:
        return False
    tokens = list(request.session.get(SESSION_KEY, []))
    return submitted in tokens


def consume_submission_token(request: HttpRequest) -> bool:
    """Strictly validate and atomically consume a single-use form token."""
    submitted = _extract_token(request)
    if not submitted:
        return False

    tokens = list(request.session.get(SESSION_KEY, []))
    if submitted not in tokens:
        return False

    tokens.remove(submitted)
    request.session[SESSION_KEY] = tokens
    request.session.modified = True
    return True
