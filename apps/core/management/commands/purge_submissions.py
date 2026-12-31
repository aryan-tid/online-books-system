from django.core.management.base import BaseCommand

from apps.core.services import purge_expired_submissions


class Command(BaseCommand):
    help = "Delete expired form submission receipts."

    def handle(self, *args, **options):
        self.stdout.write(f"Removed {purge_expired_submissions()} expired receipts.")
