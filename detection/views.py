from rest_framework import generics

from exams.api import IsStudent
from .serializers import FlagEventSerializer


class LogFlagEventView(generics.CreateAPIView):
    """The exam page posts here when it sees a tab switch, copy/paste or fullscreen exit."""
    permission_classes = [IsStudent]
    serializer_class = FlagEventSerializer
