from django.db import models

from exams.models import Attempt


class FlagEvent(models.Model):
    """A single suspicious event recorded during an exam attempt."""

    class EventType(models.TextChoices):
        TAB_SWITCH = "TAB_SWITCH", "Tab or window switch"
        COPY_PASTE = "COPY_PASTE", "Copy/paste attempt"
        FULLSCREEN_EXIT = "FULLSCREEN_EXIT", "Left fullscreen"
        FAST_ANSWER = "FAST_ANSWER", "Correct answer faster than reading time"
        NO_FACE = "NO_FACE", "No face seen by the camera"
        MULTIPLE_FACES = "MULTIPLE_FACES", "More than one face seen"
        CAMERA_OFF = "CAMERA_OFF", "Camera stopped or unavailable"

    attempt = models.ForeignKey(Attempt, on_delete=models.CASCADE, related_name="flags")
    event_type = models.CharField(max_length=20, choices=EventType.choices)
    detail = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at"]

    def __str__(self):
        return f"{self.event_type} - {self.attempt}"
