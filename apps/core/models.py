"""Committed form submissions shared by all application workers."""

from django.conf import settings
from django.db import models


class Submission(models.Model):
    key = models.CharField(max_length=64, primary_key=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    action = models.CharField(max_length=512)
    fingerprint = models.CharField(max_length=64)
    expires_at = models.DateTimeField(db_index=True)
    result_url = models.CharField(max_length=512, blank=True)
