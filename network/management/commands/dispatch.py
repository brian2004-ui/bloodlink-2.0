import os
from base64 import b64encode
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from django.conf import settings
from django.core.mail import send_mail
from django.core.management.base import BaseCommand
from django.db import transaction

from network.models import Delivery
from network.services import expire


def send(job):
    u = job.notice.user
    text = "BloodLink · A new update is available. Sign in to review it."
    if not u.is_active or not getattr(u.profile, job.channel + "_alerts"):
        return "Skipped"
    if job.channel == "email":
        if not settings.EMAIL_HOST:
            return "Unconfigured"
        if not send_mail("BloodLink update", text, None, [u.email]):
            raise ValueError()
    else:
        if not u.profile.phone or u.profile.verified_phone != u.profile.phone:
            return "Unverified"
        sid, token, number = [
            os.getenv(k) for k in ["TWILIO_SID", "TWILIO_TOKEN", "TWILIO_FROM"]
        ]
        if not all([sid, token, number]):
            return "Unconfigured"
        auth = b64encode(f"{sid}:{token}".encode()).decode()
        req = Request(
            f"https://api.twilio.com/2010-04-01/Accounts/{sid}/Messages.json",
            data=urlencode(
                {"To": u.profile.phone, "From": number, "Body": text}
            ).encode(),
            headers={"Authorization": "Basic " + auth},
        )
        with urlopen(req, timeout=8) as response:
            if response.status != 201:
                raise ValueError()
    return "Accepted"


class Command(BaseCommand):
    help = "Expire requests and submit up to 100 queued alerts"

    def handle(self, **kwargs):
        expire()
        for pk in list(
            Delivery.objects.filter(status__in=["Queued", "Retry"])
            .order_by("pk")
            .values_list("pk", flat=True)[:100]
        ):
            with transaction.atomic():
                job = Delivery.objects.select_for_update().get(pk=pk)
                if job.status not in ["Queued", "Retry"]:
                    continue
                job.attempts += 1
                try:
                    job.status = send(job)
                except Exception:
                    job.status = "Retry" if job.attempts < 3 else "Failed"
                job.save()
