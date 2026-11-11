from django.urls import path

from .views import LogFlagEventView

urlpatterns = [
    path("events/", LogFlagEventView.as_view(), name="log-flag-event"),
]
