from django import forms
from django.contrib.auth.forms import AuthenticationForm, UserCreationForm
from django.contrib.auth.models import User
from django.utils import timezone

from .models import Need, Profile


class Register(UserCreationForm):
    username = forms.EmailField(label="Email address", max_length=150)

    class Meta:
        model = User
        fields = ["username"]

    def clean_username(self):
        value = self.cleaned_data["username"].lower()
        if User.objects.filter(username__iexact=value).exists():
            raise forms.ValidationError("Address unavailable.")
        return value


class Details(forms.ModelForm):
    class Meta:
        model = Profile
        fields = [
            "name",
            "city",
            "phone",
            "group",
            "license",
            "address",
            "available",
            "email_alerts",
            "sms_alerts",
        ]

    def __init__(self, *args, hospital, **kwargs):
        super().__init__(*args, **kwargs)
        for k in ["group", "available"] if hospital else ["license", "address"]:
            self.fields.pop(k)
        for k in ["license", "address"] if hospital else ["group"]:
            self.fields[k].required = True
        self.fields[
            "sms_alerts"
        ].help_text = (
            "Requires staff verification of your phone and a configured SMS provider."
        )
        self.fields[
            "email_alerts"
        ].help_text = (
            "Requires a configured email provider. In-app updates are always available."
        )
        self.fields["name"].label = "Hospital name" if hospital else "Full name"
        self.fields[
            "phone"
        ].help_text = "International format, including + and country code."
        if self.instance.pk and hospital and self.instance.verified:
            for k in ["name", "license", "city", "address", "phone"]:
                self.fields[k].disabled = True
        if self.instance.pk and not hospital and self.instance.match_set.exists():
            self.fields["group"].disabled = True


class RequestForm(forms.ModelForm):
    class Meta:
        model = Need
        fields = ["group", "units", "urgency", "expires", "details"]
        widgets = {"expires": forms.DateTimeInput(attrs={"type": "datetime-local"})}
        labels = {"expires": "Expires (UTC)"}

    def clean_expires(self):
        value = self.cleaned_data["expires"]
        if value <= timezone.now():
            raise forms.ValidationError("Choose a future time.")
        return value


class SignIn(AuthenticationForm):
    username = forms.CharField(
        label="Email or administrator username",
        max_length=150,
        widget=forms.TextInput(attrs={"autocomplete": "username"}),
    )

    def clean_username(self):
        value = self.cleaned_data["username"]
        return value.lower() if "@" in value else value
