from django.contrib import admin
from django.db.models import Count

from detection.models import FlagEvent

from .models import (
    Answer, Attempt, AttemptQuestion, Choice, Course, Exam,
    ExamBlueprintRule, Question, Topic,
)


class ChoiceInline(admin.TabularInline):
    model = Choice
    extra = 4


@admin.register(Question)
class QuestionAdmin(admin.ModelAdmin):
    list_display = ("short_text", "course", "topic", "question_type", "difficulty", "marks", "status")
    list_filter = ("course", "topic", "question_type", "difficulty", "status")
    search_fields = ("text",)
    inlines = [ChoiceInline]

    @admin.display(description="Question")
    def short_text(self, obj):
        return obj.text[:70]


@admin.register(Topic)
class TopicAdmin(admin.ModelAdmin):
    list_display = ("name", "course")
    list_filter = ("course",)


class BlueprintInline(admin.TabularInline):
    model = ExamBlueprintRule
    extra = 1


@admin.register(Exam)
class ExamAdmin(admin.ModelAdmin):
    list_display = ("title", "course", "duration_minutes", "start_time", "is_published")
    list_filter = ("course", "is_published")
    inlines = [BlueprintInline]


class AttemptQuestionInline(admin.TabularInline):
    model = AttemptQuestion
    extra = 0
    readonly_fields = ("question", "position", "option_order")
    can_delete = False


class FlagEventInline(admin.TabularInline):
    model = FlagEvent
    extra = 0
    readonly_fields = ("event_type", "detail", "created_at")
    can_delete = False

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(Attempt)
class AttemptAdmin(admin.ModelAdmin):
    list_display = ("student", "exam", "started_at", "submitted_at", "score", "flag_count")
    list_filter = ("exam",)
    inlines = [AttemptQuestionInline, FlagEventInline]

    def get_queryset(self, request):
        return super().get_queryset(request).annotate(_flags=Count("flags"))

    @admin.display(description="Flags", ordering="_flags")
    def flag_count(self, obj):
        return obj._flags


admin.site.register([Course, Answer])
