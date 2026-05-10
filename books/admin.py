"""Регистрация моделей в Django Admin."""

from django.contrib import admin

from .models import (
    Book,
    BookCopy,
    BookRequest,
    BorrowRecord,
    Demand,
    Library,
    RedistributionAction,
    RedistributionPlan,
    UserProfile,
)


@admin.register(Library)
class LibraryAdmin(admin.ModelAdmin):
    """Административный интерфейс для библиотек."""

    list_display = ("name", "address", "capacity", "current_stock", "available_capacity")
    search_fields = ("name", "address")


@admin.register(Book)
class BookAdmin(admin.ModelAdmin):
    """Административный интерфейс для книг."""

    list_display = ("title", "author", "isbn", "genre")
    list_filter = ("genre",)
    search_fields = ("title", "author", "isbn")


@admin.register(BookCopy)
class BookCopyAdmin(admin.ModelAdmin):
    """Административный интерфейс для физических копий книг."""

    list_display = ("book", "library", "status")
    list_filter = ("status", "library")
    search_fields = ("book__title", "book__author")
    autocomplete_fields = ("book", "library")


@admin.register(BorrowRecord)
class BorrowRecordAdmin(admin.ModelAdmin):
    """Административный интерфейс для истории выдач."""

    list_display = ("book_copy", "library", "borrowed_at", "returned_at", "is_active")
    list_filter = ("library", "borrowed_at")
    search_fields = ("book_copy__book__title", "library__name")
    readonly_fields = ("borrowed_at",)

    @admin.display(boolean=True, description="Активна")
    def is_active(self, obj: BorrowRecord) -> bool:
        """Возвращает True если книга ещё не возвращена."""
        return obj.returned_at is None


@admin.register(Demand)
class DemandAdmin(admin.ModelAdmin):
    """Административный интерфейс для просмотра рассчитанного спроса."""

    list_display = ("book", "library", "borrow_count", "score", "period_days", "calculated_at")
    list_filter = ("library", "period_days")
    search_fields = ("book__title", "library__name")
    readonly_fields = ("calculated_at",)
    ordering = ("-score",)


class RedistributionActionInline(admin.TabularInline):
    """Встроенный список действий внутри плана перераспределения."""

    model = RedistributionAction
    extra = 0
    readonly_fields = ("reason",)
    fields = ("book", "from_library", "to_library", "quantity", "reason", "status")


@admin.register(RedistributionPlan)
class RedistributionPlanAdmin(admin.ModelAdmin):
    """Административный интерфейс для планов перераспределения."""

    list_display = ("__str__", "status", "created_at", "action_count")
    list_filter = ("status",)
    readonly_fields = ("created_at",)
    inlines = (RedistributionActionInline,)

    @admin.display(description="Действий")
    def action_count(self, obj: RedistributionPlan) -> int:
        """Количество действий в плане."""
        return obj.actions.count()


@admin.register(UserProfile)
class UserProfileAdmin(admin.ModelAdmin):
    """Административный интерфейс для профилей пользователей."""

    list_display = ("user", "role", "library")
    list_filter = ("role", "library")
    search_fields = ("user__username", "library__name")
    autocomplete_fields = ("library",)


@admin.register(BookRequest)
class BookRequestAdmin(admin.ModelAdmin):
    """Административный интерфейс для заявок на книги."""

    list_display = ("book", "library", "requested_at", "fulfilled")
    list_filter = ("fulfilled", "library")
    search_fields = ("book__title", "library__name")
    readonly_fields = ("requested_at",)


@admin.register(RedistributionAction)
class RedistributionActionAdmin(admin.ModelAdmin):
    """Административный интерфейс для отдельных действий перераспределения."""

    list_display = ("book", "from_library", "to_library", "quantity", "status", "plan")
    list_filter = ("status", "from_library", "to_library")
    search_fields = ("book__title", "from_library__name", "to_library__name")
