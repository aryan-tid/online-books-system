"""Commit each signed submission and its business writes in the same transaction."""

from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from .models import Submission


@transaction.atomic
def execute_submission(*, key, user, action, fingerprint, lifetime, operation):
    record, created = Submission.objects.get_or_create(
        key=key,
        defaults={
            "user": user, "action": action, "fingerprint": fingerprint,
            "expires_at": timezone.now() + timedelta(seconds=lifetime),
        },
    )
    if not created:
        return record, None

    response = operation()
    if response.status_code >= 400:
        transaction.set_rollback(True)
    elif result := getattr(response, "submission_result", ""):
        record.result_url = result
        record.save(update_fields=["result_url"])
    return record, response


def purge_expired_submissions():
    return Submission.objects.filter(expires_at__lt=timezone.now()).delete()[0]
