from django.db import transaction
from django.utils import timezone

from .models import Delivery, Donation, Event, Match, Need, Notice, Profile


def notify(p, message):
    n = Notice.objects.create(user=p.user, message=message)
    for channel, enabled in [("email", p.email_alerts), ("sms", p.sms_alerts)]:
        if enabled:
            Delivery.objects.create(notice=n, channel=channel)


def invite(n, p):
    score = n.score(p)
    if score:
        m, new = Match.objects.get_or_create(need=n, donor=p, defaults={"score": score})
        if new:
            notify(p, f"{n.get_urgency_display()} request · {n} in {n.hospital.city}")
        elif m.score != score:
            m.score = score
            m.save(update_fields=["score"])


def transition(n, state, user):
    n.state = state
    n.save()
    message = f"{n} · {state} · {n.received}/{n.units} units"
    Event.objects.create(
        actor=user, action=f"Request {n.pk} {state} {n.received}/{n.units}"
    )
    notify(n.hospital, message)
    if state == "Active":
        for p in (
            Profile.objects.filter(hospital=False, available=True, user__is_active=True)
            .select_related("user")
            .prefetch_related("assessment_set")
        ):
            invite(n, p)
    else:
        responses = ["Interested"]
        if state in {"Cancelled", "Expired", "Fulfilled"}:
            responses.append("Donated")
        for m in n.match_set.filter(response__in=responses).select_related("donor"):
            notify(m.donor, message)


@transaction.atomic
def expire():
    for n in Need.objects.select_for_update().filter(
        state__in=["Pending", "Active", "Partial"], expires__lte=timezone.now()
    ):
        transition(n, "Expired", None)


def verify(p, user, flag):
    p.verified = flag
    p.save()
    Event.objects.create(actor=user, action=f"Hospital {p.pk} verified={flag}")
    notify(
        p,
        "Hospital verified. You can publish requests."
        if flag
        else "Verification paused. Contact the administrator.",
    )
    if not flag:
        for n in Need.objects.select_for_update().filter(
            hospital=p, state__in=["Active", "Partial"]
        ):
            transition(n, "Cancelled", user)


def confirm(m):
    m.response = "Donated"
    m.save()
    donation = Donation.objects.create(match=m)
    donation.record_review()
    notify(m.donor, "Donation recorded. Screening invitations paused pending review.")
    for other in Match.objects.filter(
        donor=m.donor,
        response="Interested",
        need__state__in=["Active", "Partial"],
        need__expires__gt=timezone.now(),
    ).select_related("need__hospital"):
        other.response = "Withdrawn"
        other.save()
        notify(
            other.need.hospital,
            f"Request #{other.need_id} · response {other.pk} · Withdrawn",
        )
