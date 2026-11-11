from django.contrib import admin
from django.contrib.auth.admin import UserAdmin

from .models import User


@admin.register(User)
class CustomUserAdmin(UserAdmin):
    fieldsets = UserAdmin.fieldsets + (("Exam System", {"fields": ("role", "matric_number")}),)
    list_display = ("username", "first_name", "last_name", "role", "matric_number")
    list_filter = ("role",)
