from django.contrib import admin
from django.db import transaction

from .models import Assessment, Delivery, Donation, Event, Match, Need, Notice, Profile
from .services import notify, transition, verify

admin.site.site_header = "BloodLink administration"
admin.site.site_url = "/dashboard/"


class History(admin.ModelAdmin):
    def has_add_permission(self, r):
        return False

    def has_delete_permission(self, r, obj=None):
        return False

    def has_change_permission(self, r, obj=None):
        return False


@admin.register(Profile)
class Profiles(admin.ModelAdmin):
    list_display = [
        "name",
        "city",
        "hospital",
        "verified",
        "user",
        "phone",
        "verified_phone",
    ]
    list_filter = ["hospital", "verified", "city"]
    search_fields = ["name", "user__email"]
    readonly_fields = ["verified", "user", "hospital"]
    actions = ["approve", "pause", "verify_phone"]

    @admin.action(description="Confirm independently verified phone numbers")
    def verify_phone(self, r, qs):
        if r.user.is_superuser:
            with transaction.atomic():
                for p in qs.select_for_update():
                    p.verified_phone = p.phone
                    p.save(update_fields=["verified_phone"])
                    Event.objects.create(
                        actor=r.user, action=f"Profile {p.pk} phone verified"
                    )

    def has_add_permission(self, r):
        return False

    def change_verification(self, r, qs, flag):
        if not r.user.is_superuser:
            return
        with transaction.atomic():
            for p in qs.filter(hospital=True, verified=not flag).select_for_update():
                verify(p, r.user, flag)

    def approve(self, r, qs):
        self.change_verification(r, qs, True)

    @admin.action(description="Pause verification and cancel open requests")
    def pause(self, r, qs):
        self.change_verification(r, qs, False)


@admin.register(Assessment)
class Reviews(admin.ModelAdmin):
    list_display = ["donor", "created", "hold", "review_on"]

    def has_change_permission(self, r, obj=None):
        return False

    def has_delete_permission(self, r, obj=None):
        return False

    def save_model(self, r, obj, form, change):
        super().save_model(r, obj, form, change)
        notify(obj.donor, "Screening review updated. Check your dashboard.")
        Event.objects.create(actor=r.user, action=f"Review {obj.pk} recorded")


@admin.register(Need)
class Requests(History):
    list_display = [
        "id",
        "hospital",
        "group",
        "urgency",
        "units",
        "received",
        "expires",
        "state",
    ]
    list_filter = ["state", "urgency", "group"]
    actions = ["cancel"]

    @admin.action(permissions=["view"], description="Cancel open requests")
    def cancel(self, r, qs):
        if r.user.is_superuser:
            with transaction.atomic():
                for n in qs.select_for_update().filter(
                    state__in=["Pending", "Active", "Partial"]
                ):
                    transition(n, "Cancelled", r.user)


@admin.register(Delivery)
class Deliveries(History):
    list_display = ["id", "channel", "status", "attempts"]
    list_filter = ["status"]


@admin.register(Event)
class Events(History):
    list_display = ["actor", "action", "created"]


@admin.register(Donation)
class Donations(History):
    list_display = ["id", "match", "date", "status"]


admin.site.register([Match, Notice], History)
