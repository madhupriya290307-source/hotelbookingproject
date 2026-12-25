import os

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import BaseCommand

from booking.models import FoodItem, Room


class Command(BaseCommand):
    help = "Load public hotel catalog (rooms & food menu) if empty, and create admin from env vars if configured."

    def handle(self, *args, **options):
        if Room.objects.count() == 0 and FoodItem.objects.count() == 0:
            self.stdout.write("Seeding initial DreamStay rooms and restaurant menu...")
            call_command("loaddata", "booking/fixtures/initial_catalog.json")
            self.stdout.write(self.style.SUCCESS("Catalog seeded successfully."))
        else:
            self.stdout.write("Catalog already populated; skipping fixture load.")

        admin_username = os.environ.get("DJANGO_SUPERUSER_USERNAME", "").strip()
        admin_password = os.environ.get("DJANGO_SUPERUSER_PASSWORD", "").strip()
        admin_email = os.environ.get("DJANGO_SUPERUSER_EMAIL", "admin@dreamstay.com").strip()
        if admin_username and admin_password:
            User = get_user_model()
            if not User.objects.filter(username=admin_username).exists():
                User.objects.create_superuser(
                    username=admin_username,
                    email=admin_email,
                    password=admin_password,
                )
                self.stdout.write(self.style.SUCCESS(f"Created admin user '{admin_username}'."))
            else:
                self.stdout.write(f"Admin user '{admin_username}' already exists.")
