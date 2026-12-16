import json

from rest_framework import serializers

from exams.models import Attempt
from .models import FlagEvent

# Events the browser may report. FAST_ANSWER is produced by the server only.
CLIENT_EVENT_TYPES = {
    FlagEvent.EventType.TAB_SWITCH,
    FlagEvent.EventType.COPY_PASTE,
    FlagEvent.EventType.FULLSCREEN_EXIT,
    FlagEvent.EventType.NO_FACE,
    FlagEvent.EventType.MULTIPLE_FACES,
    FlagEvent.EventType.CAMERA_OFF,
}
MAX_EVENTS_PER_ATTEMPT = 500
MAX_DETAIL_CHARS = 500


class FlagEventSerializer(serializers.ModelSerializer):
    attempt = serializers.PrimaryKeyRelatedField(queryset=Attempt.objects.all())

    class Meta:
        model = FlagEvent
        fields = ["id", "attempt", "event_type", "detail", "created_at"]
        read_only_fields = ["id", "created_at"]

    def validate_event_type(self, value):
        if value not in CLIENT_EVENT_TYPES:
            raise serializers.ValidationError("This event type is recorded by the server only.")
        return value

    def validate_detail(self, value):
        if not isinstance(value, dict):
            raise serializers.ValidationError("Detail must be an object.")
        if len(json.dumps(value)) > MAX_DETAIL_CHARS:
            raise serializers.ValidationError("Detail is too large.")
        return value

    def validate_attempt(self, attempt):
        # A student may only log events against their own, still-open attempt.
        request = self.context["request"]
        if attempt.student_id != request.user.id:
            raise serializers.ValidationError("Not your attempt.")
        if attempt.submitted_at is not None:
            raise serializers.ValidationError("Attempt already submitted.")
        if attempt.flags.count() >= MAX_EVENTS_PER_ATTEMPT:
            raise serializers.ValidationError("Too many events for this attempt.")
        return attempt
