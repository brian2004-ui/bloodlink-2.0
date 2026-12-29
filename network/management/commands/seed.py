from datetime import timedelta

from django.conf import settings
from django.contrib.auth.models import User
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from network.models import Need, Profile
from network.services import transition


class Command(BaseCommand):
    help = "Create synthetic records with disabled passwords in an empty development database"

    @transaction.atomic
    def handle(self, **options):
        if not settings.DEBUG or User.objects.exists():
            raise CommandError("Requires empty development database")
        for i, (name, group) in enumerate(
            [("Riverside Medical Centre", ""), ("Alex Demo", "O-"), ("Sam Demo", "B+")]
        ):
            u = User.objects.create_user(
                f"demo{i}@example.invalid", f"demo{i}@example.invalid"
            )
            p = Profile.objects.create(
                name=name,
                group=group,
                user=u,
                city="Nairobi",
                available=bool(group),
                hospital=not group,
                verified=not group,
                phone="+12025550100",
                address="Example Avenue",
            )
            if not i:
                h = p
        for i, g in enumerate(["A+", "O-", "B+"]):
            transition(
                Need(
                    hospital=h,
                    units=i + 2,
                    urgency=3 - i,
                    group=g,
                    expires=timezone.now() + timedelta(days=i + 1),
                ),
                "Active",
                h.user,
            )
