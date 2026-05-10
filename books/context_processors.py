"""Контекстные процессоры приложения books."""

from django.http import HttpRequest

from books.utils import get_or_create_profile


def user_profile(request: HttpRequest) -> dict:
    """Добавляет профиль и роль текущего пользователя в контекст всех шаблонов."""
    if not request.user.is_authenticated:
        return {"profile": None, "is_owner": False}
    profile = get_or_create_profile(request)
    return {"profile": profile, "is_owner": profile.is_owner()}
