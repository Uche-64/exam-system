from django import forms

from .models import Course


class ImportForm(forms.Form):
    course = forms.ModelChoiceField(queryset=Course.objects.all(), help_text="The questions are added to this course.")
    file = forms.FileField(help_text="A .csv or .json file, up to 5 MB.")
    default_topic = forms.CharField(
        required=False, max_length=100,
        help_text="Used for questions that have no topic or category column. Leave empty to use General.",
    )
