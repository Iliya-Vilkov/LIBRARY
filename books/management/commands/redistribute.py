"""
Management-команда для запуска полного цикла перераспределения.

Шаги:
1. Пересчитать спрос (demand.calculate_demand)
2. Построить план перераспределения (redistribution.build_redistribution_plan)
3. Вывести план в консоль в читаемом виде

Использование:
    python manage.py redistribute
    python manage.py redistribute --period 60   # горизонт анализа 60 дней
    python manage.py redistribute --notes "Плановый квартальный пересмотр"
"""

from typing import Any

from django.core.management.base import BaseCommand

from books.models import RedistributionPlan
from books.services.demand import DEFAULT_PERIOD_DAYS, calculate_demand
from books.services.redistribution import build_redistribution_plan


class Command(BaseCommand):
    """Пересчитывает спрос и строит план перераспределения книг."""

    help = "Запускает расчёт спроса и генерирует план перераспределения книг"

    def add_arguments(self, parser):
        """Регистрирует аргументы командной строки."""
        parser.add_argument(
            "--period",
            type=int,
            default=DEFAULT_PERIOD_DAYS,
            help=f"Горизонт анализа в днях (по умолчанию: {DEFAULT_PERIOD_DAYS})",
        )
        parser.add_argument(
            "--notes",
            type=str,
            default="",
            help="Произвольная заметка к плану",
        )

    def handle(self, *args, **options):
        """Точка входа команды."""
        period = options["period"]
        notes = options["notes"]
        style: Any = self.style

        self.stdout.write(f"\n[1/2] Расчёт спроса за последние {period} дней...")
        demand_count = calculate_demand(period_days=period)
        self.stdout.write(style.SUCCESS(f"      Обновлено записей спроса: {demand_count}"))

        self.stdout.write("\n[2/2] Построение плана перераспределения...")
        plan = build_redistribution_plan(notes=notes)
        action_count = plan.actions.count()
        self.stdout.write(
            style.SUCCESS(f"      План #{plan.pk} создан, действий: {action_count}")
        )

        self._print_plan(plan)

    def _print_plan(self, plan: RedistributionPlan) -> None:
        """Выводит план перераспределения в читаемом виде."""
        style: Any = self.style
        actions = (
            plan.actions
            .select_related("book", "from_library", "to_library")
            .order_by("book__title", "from_library__name")
        )

        if not actions.exists():
            self.stdout.write(style.WARNING("\nДисбаланс не обнаружен — перемещения не требуются."))
            return

        self.stdout.write("\n" + "=" * 70)
        self.stdout.write(
            f"  ПЛАН ПЕРЕРАСПРЕДЕЛЕНИЯ #{plan.pk}  |  {plan.created_at:%d.%m.%Y %H:%M}"
        )
        self.stdout.write("=" * 70)

        current_book = None
        for action in actions:
            if action.book != current_book:
                current_book = action.book
                self.stdout.write(f"\n  Книга: «{action.book.title}»  /  {action.book.author}")
                self.stdout.write(f"  Жанр: {action.book.get_genre_display()}")
                self.stdout.write("  " + "-" * 60)

            self.stdout.write(
                f"    {action.from_library.name:<20} ->  "
                f"{action.to_library.name:<20}  [{action.quantity} шт.]"
            )
            self.stdout.write(f"    Причина: {action.reason}")
            self.stdout.write("")

        self.stdout.write("=" * 70)
        self.stdout.write(style.SUCCESS(f"  Итого перемещений: {actions.count()}"))
        self.stdout.write(f"  Статус плана: {plan.get_status_display()}")
        self.stdout.write("=" * 70 + "\n")
