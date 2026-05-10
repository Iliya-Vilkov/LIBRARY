"""Вспомогательные функции приложения books."""

from books.models import UserProfile


def get_or_create_profile(request) -> UserProfile:
    """Возвращает профиль пользователя, кэшируя результат на объекте запроса."""
    if not hasattr(request, "books_profile_cache"):
        default_role = (
            UserProfile.Role.OWNER if request.user.is_superuser else UserProfile.Role.LIBRARY_ADMIN
        )
        profile, _ = UserProfile.objects.select_related("library").get_or_create(
            user=request.user,
            defaults={"role": default_role},
        )
        request.books_profile_cache = profile  # type: ignore[attr-defined]
    return request.books_profile_cache  # type: ignore[attr-defined]
