from datetime import timedelta

from django.conf import settings
from django.contrib.auth.models import User
from django.core.validators import MinValueValidator, RegexValidator
from django.db import models as m
from django.utils import timezone

GROUPS = [(a + b, a + b) for a in ("O", "A", "B", "AB") for b in ("+", "-")]


def compatible(d, r):
    return (d[:-1] in ("O", r[:-1]) or r[:-1] == "AB") and (
        d[-1] == "-" or r[-1] == "+"
    )


class Profile(m.Model):
    user = m.OneToOneField(User, on_delete=m.PROTECT)
    hospital = m.BooleanField(default=False)
    name = m.CharField(max_length=90)
    city = m.CharField(max_length=70, db_index=True)
    phone = m.CharField(
        max_length=16,
        validators=[
            RegexValidator(
                r"^\+[1-9]\d{7,14}$", "Include country code, e.g. +254712345678"
            )
        ],
    )
    group = m.CharField("Blood group", choices=GROUPS, max_length=3, blank=True)
    address = m.CharField(max_length=160, blank=True)
    license = m.CharField("Registration number", max_length=80, blank=True)
    verified = m.BooleanField(default=False)
    available = m.BooleanField("Available for screening invitations", default=False)
    email_alerts = m.BooleanField(default=False)
    sms_alerts = m.BooleanField(default=False)
    verified_phone = m.CharField(max_length=16, blank=True, editable=False)

    def __str__(self):
        return self.name

    @property
    def review(self):
        return self.assessment_set.first()

    @property
    def ready(self):
        a = self.review
        return (
            self.user.is_active
            and self.available
            and not self.hospital
            and bool(self.group)
            and (
                not a
                or (
                    not a.hold
                    and (not a.review_on or a.review_on <= timezone.localdate())
                )
            )
        )


class Assessment(m.Model):
    donor = m.ForeignKey(
        Profile, on_delete=m.PROTECT, limit_choices_to={"hospital": False}
    )
    hold = m.BooleanField(default=True)
    review_on = m.DateField(null=True, blank=True)
    created = m.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-pk"]


class Need(m.Model):
    hospital = m.ForeignKey(Profile, on_delete=m.PROTECT)
    group = m.CharField("Recipient blood group", choices=GROUPS, max_length=3)
    units = m.PositiveSmallIntegerField(validators=[MinValueValidator(1)])
    received = m.PositiveSmallIntegerField(default=0)
    urgency = m.IntegerField(choices=[(1, "Routine"), (2, "Urgent"), (3, "Critical")])
    details = m.CharField(
        "Collection instructions (no patient data)", max_length=240, blank=True
    )
    expires = m.DateTimeField(db_index=True)
    created = m.DateTimeField(auto_now_add=True)
    state = m.CharField(
        max_length=12,
        default="Pending",
        db_index=True,
        choices=[
            (s, s)
            for s in (
                "Pending",
                "Active",
                "Partial",
                "Fulfilled",
                "Cancelled",
                "Expired",
            )
        ],
    )

    class Meta:
        ordering = ["-urgency", "expires"]
        constraints = [
            m.CheckConstraint(
                condition=m.Q(received__lte=m.F("units"), units__gt=0),
                name="valid_progress",
            )
        ]

    @property
    def open(self):
        return (
            self.state in ("Active", "Partial")
            and self.expires > timezone.now()
            and self.hospital.verified
            and self.hospital.user.is_active
        )

    def score(self, p):
        if not (self.open and p.ready and compatible(p.group, self.group)):
            return 0
        local = p.city.casefold() == self.hospital.city.casefold()
        if not local and self.urgency < 3:
            return 0
        return self.urgency * 100 + 50 * local + 20 * (p.group == self.group)

    def __str__(self):
        return f"#{self.pk} · {self.group} · {self.hospital.name}"


class Match(m.Model):
    need = m.ForeignKey(Need, on_delete=m.PROTECT)
    donor = m.ForeignKey(Profile, on_delete=m.PROTECT)
    score = m.PositiveSmallIntegerField()
    response = m.CharField(max_length=15, default="Invited")
    updated = m.DateTimeField(auto_now=True)

    class Meta:
        unique_together = [("need", "donor")]
        ordering = ["-score", "pk"]


class Donation(m.Model):
    match = m.OneToOneField(Match, on_delete=m.PROTECT)
    date = m.DateField(default=timezone.localdate)
    status = m.CharField(max_length=15, default="Confirmed")

    def record_review(self):
        days = settings.REVIEW_DAYS
        Assessment.objects.create(
            donor=self.match.donor,
            hold=True,
            review_on=self.date + timedelta(days=days) if days > 0 else None,
        )


class Notice(m.Model):
    user = m.ForeignKey(User, on_delete=m.CASCADE)
    message = m.CharField(max_length=300)
    created = m.DateTimeField(auto_now_add=True)
    read = m.BooleanField(default=False)

    class Meta:
        ordering = ["-pk"]


class Delivery(m.Model):
    notice = m.ForeignKey(Notice, on_delete=m.CASCADE)
    channel = m.CharField(max_length=5)
    status = m.CharField(max_length=20, default="Queued", db_index=True)
    attempts = m.PositiveSmallIntegerField(default=0)


class Event(m.Model):
    actor = m.ForeignKey(User, on_delete=m.PROTECT, null=True)
    action = m.CharField(max_length=120)
    created = m.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-pk"]
