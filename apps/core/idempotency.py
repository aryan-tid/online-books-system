"""Stateless form issuance, durable consumption, and checkout replay responses."""

import json
import secrets
from functools import wraps
from hashlib import sha256

from django.contrib import messages
from django.core import signing
from django.http import HttpResponse, JsonResponse
from django.shortcuts import redirect

from .http import is_ajax_request
from .services import execute_submission

TOKEN_LIFETIME = 7200


def _signer(request, action):
    # The session identifier is part of the signing salt, never the rendered token.
    return signing.TimestampSigner(salt=f"obs.form:{request.user.pk}:{request.session.session_key}:{action}")


def issue_submission_token(request, action):
    return _signer(request, action).sign(secrets.token_urlsafe(24))


def _fingerprint(request):
    data = [(k, request.POST.getlist(k)) for k in sorted(request.POST)
            if k not in {"csrfmiddlewaretoken", "submission_token"}]
    for name in sorted(request.FILES):
        for upload in request.FILES.getlist(name):
            digest = sha256()
            for chunk in upload.chunks():
                digest.update(chunk)
            upload.seek(0)
            data.append((name, digest.hexdigest()))
    return sha256(json.dumps(data).encode()).hexdigest()


def _reject(request, message):
    if is_ajax_request(request):
        return JsonResponse({"error": message, "refresh": True}, status=409)
    return HttpResponse(message, content_type="text/plain", status=409)


def single_submission(view):
    """Protect POSTs after authorization. Never cache response HTML or submitted PII."""
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        if request.method != "POST":
            return view(request, *args, **kwargs)
        token = request.POST.get("submission_token") or request.headers.get("X-Submission-Token", "")
        try:
            _signer(request, request.path).unsign(token, max_age=TOKEN_LIFETIME)
        except signing.SignatureExpired:
            return _reject(request, "This form expired. Refresh the page and try again.")
        except signing.BadSignature:
            return _reject(request, "Invalid form token. Refresh the page and try again.")

        fingerprint = _fingerprint(request)
        record, response = execute_submission(
            key=sha256(token.encode()).hexdigest(), user=request.user, action=request.path,
            fingerprint=fingerprint, lifetime=TOKEN_LIFETIME, operation=lambda: view(request, *args, **kwargs),
        )
        if response is not None:
            return response
        if record.fingerprint != fingerprint:
            return _reject(request, "This form was submitted with different details. Refresh the page.")
        message = "This request was already processed."
        if not record.result_url:
            return _reject(request, message)
        if is_ajax_request(request):
            return JsonResponse({"redirect_url": record.result_url, "message": message})
        messages.info(request, message)
        return redirect(record.result_url)

    return wrapped
