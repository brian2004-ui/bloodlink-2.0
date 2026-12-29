from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Count
from django.db.models.functions import TruncMonth
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from .forms import Details, Register, RequestForm
from .models import Delivery, Donation, Event, Match, Need, Profile
from .services import confirm, expire, invite, notify, transition, verify


class Guard:
    def __init__(self, get_response):
        self.next = get_response

    def __call__(self, r):
        if r.method == "POST" and r.path.startswith(
            ("/accounts/login", "/accounts/password_reset", "/join/", "/admin/login")
        ):
            key = "limit:" + r.META.get("REMOTE_ADDR", "local") + r.path
            cache.add(key, 0, 300)
            if cache.incr(key) > 20:
                return HttpResponse("Please retry in five minutes.", status=429)
        response = self.next(r)
        response["Cache-Control"] = "private, no-store"
        if not r.path.startswith("/admin/"):
            response["Content-Security-Policy"] = (
                "default-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'"
            )
        return response


def home(r):
    return render(r, "home.html")


@transaction.atomic
def join(r, role):
    if r.user.is_authenticated:
        return redirect("dashboard")
    if role not in ("hospital", "donor"):
        raise PermissionDenied
    hospital = role == "hospital"
    data = r.POST if r.method == "POST" else None
    account = Register(data)
    form = Details(data, hospital=hospital)
    if account.is_valid() and form.is_valid():
        u = account.save(commit=False)
        u.email = u.username
        u.save()
        p = form.save(commit=False)
        p.user = u
        p.hospital = hospital
        p.save()
        Event.objects.create(actor=u, action=role + " registered")
        login(r, u)
        return redirect("dashboard")
    return render(
        r,
        "form.html",
        dict(
            form=form,
            account=account,
            title=role.capitalize() + " registration",
            button="Create account",
        ),
    )


def member(r, lock=False):
    qs = Profile.objects.select_for_update() if lock else Profile.objects
    return get_object_or_404(qs, user=r.user)


@login_required
@transaction.atomic
def profile(r):
    p = member(r, True)
    form = Details(
        r.POST if r.method == "POST" else None, instance=p, hospital=p.hospital
    )
    if form.is_valid():
        form.save()
        if not p.hospital and set(form.changed_data) & {
            "available",
            "city",
            "name",
            "phone",
        }:
            for m in p.match_set.filter(response="Interested").select_related(
                "need__hospital"
            ):
                if m.need.open:
                    m.response = "Withdrawn"
                    m.save()
                    notify(
                        m.need.hospital,
                        f"Response {m.pk} withdrawn after profile change.",
                    )
            Event.objects.create(actor=r.user, action="Donor preferences updated")
        messages.success(r, "Preferences saved.")
        return redirect("dashboard")
    return render(
        r,
        "form.html",
        dict(form=form, title="My profile", button="Save changes", editing=True, p=p),
    )


@login_required
def dashboard(r):
    expire()
    if r.user.is_superuser:
        return reports(r)
    if r.user.is_staff:
        return redirect("/admin/")
    p = member(r)
    ctx = dict(
        p=p,
        notices=r.user.notice_set.all()[:30],
    )
    if p.hospital:
        needs = list(
            p.need_set.all().prefetch_related(
                "match_set__donor__user", "match_set__donor__assessment_set"
            )
        )
        for n in needs:
            n.matches = [
                m
                for m in n.match_set.all()
                if n.open
                and n.score(m.donor)
                and m.response in ["Interested", "Invited"]
            ]
        ctx.update(
            needs=needs,
            total=sum(n.received for n in needs),
            active=sum(n.open for n in needs),
            done=sum(n.state == "Fulfilled" for n in needs),
        )
    else:
        needs = Need.objects.filter(
            state__in=["Active", "Partial"],
            hospital__verified=True,
            hospital__user__is_active=True,
        ).select_related("hospital__user")
        for n in needs:
            invite(n, p)
        matches = [
            m
            for m in p.match_set.select_related("need__hospital__user")
            if m.need.score(p)
        ]
        ctx.update(
            matches=matches,
            nearby=[
                n
                for n in needs
                if n.open
                and n.hospital.city.casefold() == p.city.casefold()
                and not n.score(p)
            ],
            history=Donation.objects.filter(match__donor=p)
            .select_related("match__need__hospital")
            .order_by("-date"),
        )
    ctx["unread"] = r.user.notice_set.filter(read=False).count()
    return render(r, "dashboard.html", ctx)


def reports(r):
    donors = Profile.objects.filter(hospital=False)
    hospitals = Profile.objects.filter(hospital=True)
    pending = hospitals.filter(verified=False)
    needs = Need.objects.all()
    charts = []
    for label, qs, key in [
        ("Blood groups", donors, "group"),
        ("Donors by city", donors, "city"),
        ("Requests by month", needs.annotate(month=TruncMonth("created")), "month"),
    ]:
        rows = list(qs.values(key).annotate(total=Count("pk")).order_by(key))
        charts.append(
            (
                label,
                [(x[key], x["total"]) for x in rows],
                max([x["total"] for x in rows] or [1]),
            )
        )
    return render(
        r,
        "reports.html",
        dict(
            charts=charts,
            pending=pending,
            events=Event.objects.select_related("actor")[:20],
            stats=[
                ("Donors", donors.count()),
                ("Hospitals", hospitals.count()),
                ("Pending verification", pending.count()),
                (
                    "Active requests",
                    needs.filter(state__in=["Active", "Partial"]).count(),
                ),
                ("Fulfilled", needs.filter(state="Fulfilled").count()),
                ("Failed alerts", Delivery.objects.filter(status="Failed").count()),
            ],
        ),
    )


@login_required
@transaction.atomic
def create(r):
    p = member(r, True)
    if not (p.hospital and p.verified):
        raise PermissionDenied
    form = RequestForm(r.POST if r.method == "POST" else None)
    if form.is_valid():
        n = form.save(commit=False)
        n.hospital = p
        transition(n, "Pending" if "draft" in r.POST else "Active", r.user)
        messages.success(r, "Request saved.")
        return redirect("dashboard")
    return render(
        r,
        "form.html",
        dict(
            form=form,
            title="New blood request",
            button="Publish request",
            draft=True,
            p=p,
        ),
    )


@login_required
@require_POST
@transaction.atomic
def act(r, action, pk):
    if action == "verify":
        if not r.user.is_superuser:
            raise PermissionDenied
        verify(
            get_object_or_404(
                Profile.objects.select_for_update(),
                pk=pk,
                hospital=True,
                verified=False,
            ),
            r.user,
            True,
        )
    elif action == "read":
        r.user.notice_set.update(read=True)
    else:
        n = get_object_or_404(Need.objects.select_for_update(), pk=pk)
        p = member(r, True)
        if action in ["Interested", "Declined", "Withdrawn"]:
            m = get_object_or_404(Match, need=n, donor=p)
            if not n.score(p) or m.response == "Donated":
                raise PermissionDenied
            if m.response != action:
                m.response = action
                m.save()
                notify(n.hospital, f"Request #{pk} · response {m.pk} · {action}")
                Event.objects.create(actor=r.user, action=f"Match {m.pk} {action}")
        else:
            if not (p.hospital and p.verified and n.hospital == p):
                raise PermissionDenied
            if not (n.open or (n.state == "Pending" and n.expires > timezone.now())):
                raise PermissionDenied
            if action == "cancel":
                transition(n, "Cancelled", r.user)
            elif action == "publish" and n.state == "Pending":
                transition(n, "Active", r.user)
            elif action == "confirm" and n.open:
                m = get_object_or_404(
                    Match,
                    need=n,
                    response="Interested",
                    pk=r.POST.get("match")
                    if r.POST.get("match", "").isdigit()
                    else None,
                )
                donor = Profile.objects.select_for_update().get(pk=m.donor_id)
                m.refresh_from_db()
                if m.response != "Interested" or not n.score(donor):
                    raise PermissionDenied
                confirm(m)
                n.received += 1
                transition(
                    n, "Fulfilled" if n.received == n.units else "Partial", r.user
                )
            else:
                raise PermissionDenied
    messages.success(r, "Update recorded.")
    return redirect("dashboard")
