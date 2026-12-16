from django.urls import path

from . import api

urlpatterns = [
    path("auth/csrf/", api.CsrfView.as_view(), name="api-csrf"),
    path("auth/login/", api.LoginView.as_view(), name="api-login"),
    path("auth/logout/", api.LogoutView.as_view(), name="api-logout"),
    path("auth/me/", api.MeView.as_view(), name="api-me"),
    path("exams/", api.ExamListView.as_view(), name="api-exams"),
    path("courses/", api.CoursesView.as_view(), name="api-courses"),
    path("exams/<int:exam_id>/start/", api.StartExamView.as_view(), name="api-start"),
    path("attempts/<int:attempt_id>/", api.AttemptView.as_view(), name="api-attempt"),
    path("attempts/<int:attempt_id>/answer/", api.AnswerView.as_view(), name="api-answer"),
    path("attempts/<int:attempt_id>/submit/", api.SubmitView.as_view(), name="api-submit"),
    path("attempts/<int:attempt_id>/result/", api.ResultView.as_view(), name="api-result"),
]
