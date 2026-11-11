from django.urls import path

from . import lecturer

urlpatterns = [
    path("", lecturer.dashboard, name="lecturer_dashboard"),
    path("exams/<int:exam_id>/", lecturer.exam_results, name="lecturer_exam"),
    path("exams/<int:exam_id>/export.csv", lecturer.exam_csv, name="lecturer_exam_csv"),
    path("attempts/<int:attempt_id>/", lecturer.attempt_detail, name="lecturer_attempt"),
]
