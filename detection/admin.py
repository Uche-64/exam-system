from django.contrib import admin

from .models import FlagEvent


@admin.register(FlagEvent)
class FlagEventAdmin(admin.ModelAdmin):
    list_display = ("created_at", "student", "exam", "event_type", "detail")
    list_filter = ("event_type", "attempt__exam")
    search_fields = ("attempt__student__username", "attempt__student__matric_number")
    list_select_related = ("attempt__student", "attempt__exam")

    @admin.display(description="Student", ordering="attempt__student__username")
    def student(self, obj):
        return obj.attempt.student

    @admin.display(description="Exam")
    def exam(self, obj):
        return obj.attempt.exam
