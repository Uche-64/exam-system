from django.contrib import admin
from django.http import HttpResponse
from django.contrib.auth import views as auth_views
from django.urls import include, path

urlpatterns = [
    path("healthz/", lambda request: HttpResponse("ok")),
    path("admin/", admin.site.urls),
    path("accounts/login/", auth_views.LoginView.as_view(), name="login"),
    path("accounts/logout/", auth_views.LogoutView.as_view(), name="logout"),
    path("api/detection/", include("detection.urls")),
    path("api/", include("exams.api_urls")),
    path("lecturer/", include("exams.lecturer_urls")),
    path("", include("exams.urls")),
]
