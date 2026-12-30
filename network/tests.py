from datetime import timedelta

from django.contrib.auth.models import User
from django.core import mail
from django.core.cache import cache
from django.core.management import call_command
from django.db import IntegrityError, transaction
from django.test import Client, TestCase, override_settings
from django.utils import timezone

from .models import (
    GROUPS,
    Assessment,
    Delivery,
    Donation,
    Event,
    Match,
    Need,
    Profile,
    compatible,
)


class Flow(TestCase):
    def setUp(self):
        cache.clear()
        import secrets

        self.password = secrets.token_urlsafe(20)
        self.admin = User.objects.create_superuser(
            "owner@example.org", password=self.password
        )
        self.d = self.register("donor")
        self.h = self.register("hospital")
        self.data = dict(
            group="A+",
            urgency=3,
            units=2,
            expires=(timezone.now() + timedelta(days=1)).strftime("%Y-%m-%dT%H:%M"),
        )

    def register(self, role):
        self.client.logout()
        email = role + "@example.org"
        response = self.client.post(
            "/join/" + role + "/",
            dict(
                username=email,
                password1=self.password,
                password2=self.password,
                name=role,
                city="Test",
                phone="+12025550123",
                available="on",
                license="ABC",
                address="Street",
                group="O-",
                email_alerts="on",
            ),
        )
        self.assertRedirects(response, "/dashboard/")
        return Profile.objects.get(user__email=email)

    def publish(self):
        self.client.force_login(self.admin)
        self.assertContains(self.client.get("/dashboard/"), "Verify hospital")
        self.assertRedirects(
            self.client.post(f"/action/verify/{self.h.pk}/"), "/dashboard/"
        )
        self.client.force_login(self.h.user)
        self.assertRedirects(
            self.client.post("/requests/new/", self.data), "/dashboard/"
        )
        return Need.objects.get()

    def test_compatibility(self):
        expected = {
            "O-": 1,
            "O+": 2,
            "A-": 2,
            "A+": 4,
            "B-": 2,
            "B+": 4,
            "AB-": 4,
            "AB+": 8,
        }
        for r, count in expected.items():
            self.assertEqual(sum(compatible(g, r) for g, _ in GROUPS), count)
        self.assertFalse(compatible("A+", "B+"))
        self.assertFalse(compatible("O+", "AB-"))

    def test_lifecycle(self):
        n = self.publish()
        m = Match.objects.get()
        self.assertNotContains(self.client.get("/dashboard/"), self.d.phone)
        self.client.force_login(self.d.user)
        self.assertContains(self.client.get("/dashboard/"), "Critical request")
        self.assertRedirects(
            self.client.post(f"/action/Interested/{n.pk}/"), "/dashboard/"
        )
        self.client.force_login(self.h.user)
        self.assertContains(self.client.get("/dashboard/"), self.d.phone)
        url = f"/action/confirm/{n.pk}/"
        self.assertRedirects(self.client.post(url, {"match": m.pk}), "/dashboard/")
        self.assertEqual(self.client.post(url, {"match": m.pk}).status_code, 404)
        self.assertFalse(self.d.ready)
        n.refresh_from_db()
        self.assertEqual(n.state, "Partial")
        u = User.objects.create_user("second")
        p = Profile.objects.create(user=u, group="A+", city="Test", available=True)
        self.client.force_login(u)
        self.client.get("/dashboard/")
        self.client.post(f"/action/Interested/{n.pk}/")
        self.client.force_login(self.h.user)
        self.assertRedirects(
            self.client.post(url, {"match": p.match_set.get().pk}), "/dashboard/"
        )
        n.refresh_from_db()
        self.assertEqual(n.state, "Fulfilled")
        self.assertEqual(Donation.objects.count(), 2)
        self.assertTrue(Event.objects.filter(action__contains="Fulfilled").exists())
        self.assertEqual(self.client.post(f"/action/cancel/{n.pk}/").status_code, 403)

    @override_settings(EMAIL_HOST="")
    def test_dispatch_expiry(self):
        self.publish()
        Need.objects.update(expires=timezone.now())
        call_command("dispatch")
        self.assertTrue(Delivery.objects.filter(status="Unconfigured").exists())
        self.assertEqual(Need.objects.get().state, "Expired")
        self.assertEqual(len(mail.outbox), 0)

    def test_access(self):
        self.assertEqual(self.client.post("/requests/new/", self.data).status_code, 403)
        self.assertEqual(
            self.client.post(f"/action/verify/{self.h.pk}/").status_code, 403
        )
        n = self.publish()
        u = User.objects.create_user("other")
        Profile.objects.create(user=u, hospital=True, verified=True)
        self.client.force_login(u)
        self.assertEqual(self.client.post(f"/action/cancel/{n.pk}/").status_code, 403)
        self.client.force_login(self.d.user)
        self.assertEqual(self.client.get("/requests/new/").status_code, 403)
        self.assertEqual(self.client.get("/admin/").status_code, 302)
        self.assertEqual(
            Client(enforce_csrf_checks=True).post("/join/donor/", {}).status_code, 403
        )

    def test_rules(self):
        n = self.publish()
        n.urgency = 1
        self.d.city = "Far"
        self.assertFalse(n.score(self.d))
        n.urgency = 3
        self.assertGreater(n.score(self.d), 0)
        self.d.available = False
        self.assertFalse(n.score(self.d))
        self.d.available = True
        Assessment.objects.create(donor=self.d)
        self.assertFalse(n.score(self.d))

    def test_validation(self):
        n = self.publish()
        self.assertContains(
            self.client.post("/requests/new/", dict(self.data, units=0)), "errorlist"
        )
        with self.assertRaises(IntegrityError), transaction.atomic():
            Need.objects.update(received=10)
        self.assertRedirects(self.client.post(f"/action/cancel/{n.pk}/"), "/dashboard/")
        self.assertEqual(Need.objects.get().state, "Cancelled")

    def test_auth(self):
        self.client.logout()
        self.assertRedirects(
            self.client.post(
                "/accounts/login/",
                dict(username=self.d.user.username, password=self.password),
            ),
            "/dashboard/",
        )
        self.client.post("/accounts/logout/")
        self.assertRedirects(
            self.client.post(
                "/accounts/password_reset/", dict(email=self.d.user.email)
            ),
            "/accounts/password_reset/done/",
        )
        self.assertEqual(len(mail.outbox), 1)
        import re

        url = re.search(
            r"https?://testserver(/accounts/reset/[^\s]+)", mail.outbox[0].body
        )[1]
        reset = self.client.get(url)
        new = self.password + "new"
        self.assertRedirects(
            self.client.post(reset.url, dict(new_password1=new, new_password2=new)),
            "/accounts/reset/done/",
        )
        self.assertTrue(self.client.login(username=self.d.user.username, password=new))

    def test_consent(self):
        n = self.publish()
        self.client.force_login(self.d.user)
        self.client.post(f"/action/Interested/{n.pk}/")
        self.assertRedirects(
            self.client.post(
                "/profile/", dict(name="donor", phone=self.d.phone, city="Test")
            ),
            "/dashboard/",
        )
        self.assertEqual(Match.objects.get().response, "Withdrawn")
        self.client.force_login(self.h.user)
        self.assertNotContains(self.client.get("/dashboard/"), self.d.phone)

    def test_draft_and_escape(self):
        self.publish()
        self.client.post(
            "/requests/new/",
            dict(self.data, draft="", details="<script>bad()</script>"),
        )
        draft = Need.objects.get(state="Pending")
        self.assertFalse(draft.match_set.exists())
        result = self.client.post(f"/action/publish/{draft.pk}/", follow=True)
        self.assertContains(result, "&lt;script&gt;")
        self.assertTrue(draft.match_set.exists())

    def test_review_window(self):
        n = self.publish()
        Assessment.objects.create(
            donor=self.d, hold=False, review_on=timezone.localdate() + timedelta(days=1)
        )
        self.assertEqual(n.score(self.d), 0)
        Assessment.objects.create(
            donor=self.d, hold=False, review_on=timezone.localdate()
        )
        self.assertGreater(n.score(self.d), 0)

    def test_admin_pages(self):
        self.publish()
        self.client.force_login(self.admin)
        for path in ["profile", "assessment", "event", "delivery", "need", "donation"]:
            self.assertEqual(
                self.client.get(f"/admin/network/{path}/").status_code, 200
            )

    @override_settings(EMAIL_HOST="mail.example.invalid")
    def test_queued_delivery(self):
        self.publish()
        call_command("dispatch")
        self.assertTrue(Delivery.objects.filter(status="Accepted").exists())
        self.assertTrue(mail.outbox)
        self.assertNotIn(self.d.phone, mail.outbox[0].body)

    def test_sign_in_throttle(self):
        self.client.logout()
        for i in range(20):
            self.client.post("/accounts/login/", {})
        self.assertEqual(self.client.post("/accounts/login/", {}).status_code, 429)

    def test_sms_gate(self):
        self.d.sms_alerts = True
        self.d.save()
        self.publish()
        call_command("dispatch")
        self.assertEqual(Delivery.objects.get(channel="sms").status, "Unverified")

    def test_all_red_cell_pairs(self):
        recipients = {
            "O-": {"O-"},
            "O+": {"O-", "O+"},
            "A-": {"O-", "A-"},
            "A+": {"O-", "O+", "A-", "A+"},
            "B-": {"O-", "B-"},
            "B+": {"O-", "O+", "B-", "B+"},
            "AB-": {"O-", "A-", "B-", "AB-"},
            "AB+": set(dict(GROUPS)),
        }
        for r, allowed in recipients.items():
            self.assertEqual({d for d, _ in GROUPS if compatible(d, r)}, allowed)

    def test_confirmation_preserves_closed_responses(self):
        current = self.publish()
        self.data["units"] = 1
        for _ in range(2):
            self.client.post("/requests/new/", self.data)
        closed, other = Need.objects.exclude(pk=current.pk).order_by("pk")
        self.client.force_login(self.d.user)
        for n in (current, closed, other):
            self.client.post(f"/action/Interested/{n.pk}/")
        self.client.force_login(self.h.user)
        self.client.post(f"/action/cancel/{closed.pk}/")
        self.client.post(
            f"/action/confirm/{current.pk}/", {"match": current.match_set.get().pk}
        )
        self.assertEqual(closed.match_set.get().response, "Interested")
        self.assertEqual(other.match_set.get().response, "Withdrawn")
        self.assertTrue(
            self.h.user.notice_set.filter(
                message__contains=f"Request #{other.pk} · response {other.match_set.get().pk} · Withdrawn"
            ).exists()
        )
        self.client.post(f"/action/cancel/{current.pk}/")
        self.assertTrue(
            self.d.user.notice_set.filter(
                message__contains=f"#{current.pk} ",
                message__endswith="Cancelled · 1/2 units",
            ).exists()
        )
