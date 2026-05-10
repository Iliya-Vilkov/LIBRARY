"""
Сервис построения плана перераспределения книг.

Алгоритм:
1. Берёт текущий спрос из таблицы Demand.
2. Для каждой книги вычисляет ожидаемое покрытие на каждую библиотеку
   пропорционально доле score этой библиотеки в суммарном score по книге.
3. Сравнивает ожидаемое покрытие с фактическим (available copies).
   Разница > 0 → дефицит (получатель), < 0 → профицит (донор).
4. Жадно формирует пары донор→получатель, соблюдая вместимость.
5. Сохраняет RedistributionPlan + RedistributionAction в одной транзакции.

Подробнее — в LOGIC.md.
"""

from dataclasses import dataclass
from typing import NamedTuple

from django.db import transaction
from django.db.models import Count

from books.models import (
    Book,
    BookCopy,
    Demand,
    Library,
    RedistributionAction,
    RedistributionPlan,
)

# Минимальный score, при котором библиотека вообще учитывается как точка спроса.
# Фильтрует библиотеки с единичными случайными выдачами.
MIN_SCORE_THRESHOLD = 1.0


class LibraryState(NamedTuple):
    """Состояние библиотеки по конкретной книге в момент анализа."""

    library: Library
    available_copies: int
    expected_copies: int

    @property
    def surplus(self) -> int:
        """Профицит: сколько копий можно отдать."""
        return max(0, self.available_copies - self.expected_copies)

    @property
    def deficit(self) -> int:
        """Дефицит: сколько копий не хватает."""
        return max(0, self.expected_copies - self.available_copies)


@dataclass
class Transfer:
    """Одно перемещение: N копий книги X из библиотеки A в B."""

    book: Book
    from_library: Library
    to_library: Library
    quantity: int
    reason: str


def build_redistribution_plan(notes: str = "") -> RedistributionPlan:
    """Строит и сохраняет план перераспределения на основе текущего спроса.

    Возвращает созданный RedistributionPlan (статус DRAFT).
    """
    # Загружаем вместимость библиотек один раз
    library_capacity: dict[int, int] = {
        lib.id: lib.available_capacity
        for lib in Library.objects.all()
    }

    transfers = _generate_transfers(library_capacity)
    plan = _save_plan(transfers, notes)
    return plan


def _generate_transfers(library_capacity: dict[int, int]) -> list[Transfer]:
    """Формирует список перемещений по всем книгам."""
    transfers: list[Transfer] = []

    # Обрабатываем книги, у которых есть хотя бы две библиотеки со спросом
    book_ids_with_demand = (
        Demand.objects
        .filter(score__gte=MIN_SCORE_THRESHOLD)
        .values("book_id")
        .annotate(lib_count=Count("library_id"))
        .filter(lib_count__gte=2)
        .values_list("book_id", flat=True)
    )

    for book_id in book_ids_with_demand:
        book = Book.objects.get(pk=book_id)
        book_transfers = _process_book(book, library_capacity)
        transfers.extend(book_transfers)

    return transfers


def _process_book(book: Book, library_capacity: dict[int, int]) -> list[Transfer]:
    """Вычисляет дефицит/профицит и строит перемещения для одной книги."""
    demands = list(
        Demand.objects
        .filter(book=book, score__gte=MIN_SCORE_THRESHOLD)
        .select_related("library")
    )

    total_score = sum(d.score for d in demands)
    if total_score == 0:
        return []

    # Считаем доступные копии по каждой библиотеке из demands
    library_ids = [d.library_id for d in demands]
    copies_per_library: dict[int, int] = {lib_id: 0 for lib_id in library_ids}
    for row in (
        BookCopy.objects
        .filter(book=book, library_id__in=library_ids, status=BookCopy.Status.AVAILABLE)
        .values("library_id")
        .annotate(cnt=Count("id"))
    ):
        copies_per_library[row["library_id"]] = row["cnt"]

    total_copies = sum(copies_per_library.values())
    if total_copies <= 1:
        return []

    # Ожидаемое покрытие пропорционально доле спроса
    states: list[LibraryState] = []
    for d in demands:
        expected = round(d.score / total_score * total_copies)
        states.append(LibraryState(
            library=d.library,
            available_copies=copies_per_library[d.library_id],
            expected_copies=expected,
        ))

    donors = sorted([s for s in states if s.surplus > 0], key=lambda s: s.surplus, reverse=True)
    receivers = sorted([s for s in states if s.deficit > 0], key=lambda s: s.deficit, reverse=True)

    return _match_donors_receivers(book, donors, receivers, library_capacity)


def _match_donors_receivers(
    book: Book,
    donors: list[LibraryState],
    receivers: list[LibraryState],
    library_capacity: dict[int, int],
) -> list[Transfer]:
    """Жадно сопоставляет доноров и получателей, формируя трансферы."""
    transfers: list[Transfer] = []

    # Мутируемые остатки профицита и дефицита
    surplus_left = {s.library.id: s.surplus for s in donors}
    deficit_left = {s.library.id: s.deficit for s in receivers}

    donor_map = {s.library.id: s.library for s in donors}
    receiver_map = {s.library.id: s.library for s in receivers}

    for r_id, r_lib in receiver_map.items():
        for d_id, d_lib in donor_map.items():
            if deficit_left[r_id] <= 0:
                break
            if surplus_left[d_id] <= 0:
                continue

            # Сколько можно передать с учётом вместимости получателя
            can_send = min(
                surplus_left[d_id],
                deficit_left[r_id],
                library_capacity.get(r_id, 0),
            )
            if can_send <= 0:
                continue

            reason = (
                f"Профицит в «{d_lib.name}» ({surplus_left[d_id]} лишних копий), "
                f"дефицит в «{r_lib.name}» ({deficit_left[r_id]} не хватает). "
                f"Передаём {can_send} шт."
            )

            transfers.append(Transfer(
                book=book,
                from_library=d_lib,
                to_library=r_lib,
                quantity=can_send,
                reason=reason,
            ))

            surplus_left[d_id] -= can_send
            deficit_left[r_id] -= can_send
            library_capacity[r_id] = library_capacity.get(r_id, 0) - can_send

    return transfers


@transaction.atomic
def _save_plan(transfers: list[Transfer], notes: str) -> RedistributionPlan:
    """Сохраняет план и все действия в одной транзакции."""
    plan = RedistributionPlan.objects.create(notes=notes)

    RedistributionAction.objects.bulk_create([
        RedistributionAction(
            plan=plan,
            book=t.book,
            from_library=t.from_library,
            to_library=t.to_library,
            quantity=t.quantity,
            reason=t.reason,
        )
        for t in transfers
    ])

    return plan
