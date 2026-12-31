"""Bootstrap a site without installing fixtures or altering existing accounts."""

import os

from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError

from apps.accounts.services import bootstrap_admin


class Command(BaseCommand):
    help = "Create the initial administrator from OBS_ADMIN_* environment variables."

    def handle(self, *args, **options):
        try:
            created = bootstrap_admin(
                username=os.environ.get("OBS_ADMIN_USERNAME", "admin"),
                email=os.environ.get("OBS_ADMIN_EMAIL", ""),
                first_name=os.environ.get("OBS_ADMIN_FIRST_NAME", "Store"),
                last_name=os.environ.get("OBS_ADMIN_LAST_NAME", ""),
                password=os.environ.get("OBS_ADMIN_PASSWORD", ""),
            )
        except ValidationError as exc:
            raise CommandError(" ".join(exc.messages)) from exc
        self.stdout.write("Administrator created." if created else "Existing administrator unchanged.")
