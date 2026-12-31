"""Use only from a private operator terminal. Never log enrollment secrets."""

import sys
from base64 import b32encode
from getpass import getpass

from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django_otp.plugins.otp_totp.models import TOTPDevice

from apps.accounts.services import enroll_admin_device


class Command(BaseCommand):
    help = "Enroll a portal administrator in TOTP using a private terminal."

    def add_arguments(self, parser):
        parser.add_argument("username")
        parser.add_argument("--replace", action="store_true")

    def handle(self, username, replace, **options):
        if not sys.stdin.isatty() or not sys.stdout.isatty():
            raise CommandError("A private interactive terminal is required.")
        device = TOTPDevice(name="Administrator")
        self.stdout.write("Add this time-based key to your authenticator. Keep it private.")
        self.stdout.write(b32encode(device.bin_key).decode("ascii"))
        token = getpass("Enter the current six-digit code to confirm: ")
        try:
            enroll_admin_device(username, device, token, replace=replace)
        except ValidationError as exc:
            raise CommandError(" ".join(exc.messages)) from exc
        self.stdout.write("Enrolled. Use the next code when signing in.")
