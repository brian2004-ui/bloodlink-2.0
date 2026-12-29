from django.contrib import admin
from django.contrib.auth.views import LoginView
from django.urls import include, path

from network import views as v
from network.forms import SignIn

urlpatterns = [
    path("", v.home, name="home"),
    path("join/<str:role>/", v.join),
    path("accounts/login/", LoginView.as_view(authentication_form=SignIn)),
    path("accounts/", include("django.contrib.auth.urls")),
    path("admin/", admin.site.urls),
    path("dashboard/", v.dashboard, name="dashboard"),
    path("profile/", v.profile),
    path("requests/new/", v.create),
    path("action/<str:action>/<int:pk>/", v.act),
]
