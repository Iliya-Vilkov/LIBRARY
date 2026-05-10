"""
Сервис расчёта спроса на книги.

Читает историю выдач (BorrowRecord) и заявки (BookRequest),
вычисляет взвешенный показатель спроса для каждой пары (книга, библиотека).
Результат сохраняется в таблицу Demand.

Алгоритм подробно описан в LOGIC.md.
"""

import math
from collections import defaultdict
from datetime import timedelta

from django.db import transaction
from django.db.models import QuerySet
from django.utils import timezone

from books.models import BookRequest, BorrowRecord, Demand

# Коэффициент затухания: чем больше λ, тем быстрее теряют вес старые выдачи.
# При λ=0.03: выдача 30 дней назад имеет вес ~0.41, 90 дней назад — ~0.07.
DECAY_LAMBDA = 0.03

# Горизонт анализа по умолчанию (дней).
DEFAULT_PERIOD_DAYS = 90

# Вес заявки относительно реальной выдачи.
# Заявка сигнализирует о неудовлетворённом спросе, но слабее фактической выдачи.
REQUEST_WEIGHT = 0.5


def calculate_demand(period_days: int = DEFAULT_PERIOD_DAYS) -> int:
    """Пересчитывает спрос для всех пар (книга, библиотека) и сохраняет в Demand.

    Учитывает как выдачи (BorrowRecord), так и заявки (BookRequest).
    Возвращает количество обновлённых/созданных записей Demand.
    """
    since = timezone.now() - timedelta(days=period_days)
    records = _fetch_records(since)
    requests = _fetch_requests(since)
    scores = _compute_scores(records, requests)
    count = _upsert_demand(scores, period_days)
    return count


def _fetch_records(since) -> QuerySet:
    """Загружает записи о выдачах за нужный период с минимумом JOIN-ов."""
    return (
        BorrowRecord.objects
        .filter(borrowed_at__gte=since)
        .select_related("book_copy__book")
        .values("book_copy__book_id", "library_id", "borrowed_at")
    )


def _fetch_requests(since) -> QuerySet:
    """Загружает заявки на отсутствующие книги за нужный период."""
    return (
        BookRequest.objects
        .filter(requested_at__gte=since)
        .values("book_id", "library_id", "requested_at")
    )


def _compute_scores(records: QuerySet, requests: QuerySet) -> dict[tuple[int, int], dict]:
    """Вычисляет borrow_count, request_count и score для каждой пары (book_id, library_id).

    score = Σ exp(−λ · days_ago) по выдачам  +  REQUEST_WEIGHT · Σ exp(−λ · days_ago) по заявкам
    """
    now = timezone.now()
    aggregated: dict[tuple[int, int], dict] = defaultdict(
        lambda: {"borrow_count": 0, "request_count": 0, "score": 0.0}
    )

    for rec in records:
        key = (rec["book_copy__book_id"], rec["library_id"])
        days_ago = (now - rec["borrowed_at"]).total_seconds() / 86400
        weight = math.exp(-DECAY_LAMBDA * days_ago)
        aggregated[key]["borrow_count"] += 1
        aggregated[key]["score"] += weight

    for req in requests:
        key = (req["book_id"], req["library_id"])
        days_ago = (now - req["requested_at"]).total_seconds() / 86400
        weight = REQUEST_WEIGHT * math.exp(-DECAY_LAMBDA * days_ago)
        aggregated[key]["request_count"] += 1
        aggregated[key]["score"] += weight

    return aggregated


@transaction.atomic
def _upsert_demand(scores: dict[tuple[int, int], dict], period_days: int) -> int:
    """Сохраняет рассчитанные значения в таблицу Demand (insert or update)."""
    count = 0
    for (book_id, library_id), data in scores.items():
        Demand.objects.update_or_create(
            book_id=book_id,
            library_id=library_id,
            defaults={
                "borrow_count": data["borrow_count"],
                "request_count": data["request_count"],
                "score": round(data["score"], 4),
                "period_days": period_days,
            },
        )
        count += 1

    return count
