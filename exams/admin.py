from django.contrib import admin
from django.core.exceptions import PermissionDenied
from django.db.models import Count
from django.template.response import TemplateResponse
from django.urls import path

from detection.models import FlagEvent

from .forms import ImportForm
from .importing import ImportProblem, import_rows, rows_from_bytes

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

    def get_urls(self):
        custom = [path("import/", self.admin_site.admin_view(self.import_view), name="exams_question_import")]
        return custom + super().get_urls()

    def import_view(self, request):
        """Upload a CSV or JSON file of questions. 'Check' only reports; 'Import' saves."""
        if not self.has_add_permission(request):
            raise PermissionDenied
        result = None
        if request.method == "POST":
            form = ImportForm(request.POST, request.FILES)
            if form.is_valid():
                upload = form.cleaned_data["file"]
                try:
                    rows = rows_from_bytes(upload.read(), upload.name)
                    result = import_rows(
                        rows, form.cleaned_data["course"], request.user,
                        default_topic=form.cleaned_data["default_topic"],
                        dry_run=request.POST.get("action") != "import",
                    )
                except ImportProblem as exc:
                    form.add_error("file", str(exc))
        else:
            form = ImportForm()
        context = {
            **self.admin_site.each_context(request),
            "title": "Import questions", "opts": self.model._meta, "form": form, "result": result,
        }
        return TemplateResponse(request, "admin/exams/question/import.html", context)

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
    list_display = ("title", "course", "duration_minutes", "start_time", "is_published", "camera_mode")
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
