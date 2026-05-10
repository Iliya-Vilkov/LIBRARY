"""
Модели системы перераспределения книг между библиотеками.

Ключевые сущности и их роли:
- Library      — библиотека с ограниченной вместимостью;
- Book         — книга как произведение (логическая единица, не физический объект);
- BookCopy     — физическая копия книги, привязанная к конкретной библиотеке;
- BorrowRecord — факт выдачи копии читателю; источник сырых данных о спросе;
- Demand       — агрегированный спрос на книгу в библиотеке; основа алгоритма перераспределения;
- RedistributionPlan   — план перераспределения (набор перемещений);
- RedistributionAction — одно перемещение N копий книги X из библиотеки A в библиотеку B.
"""
from typing import TYPE_CHECKING

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import models

User = get_user_model()

if TYPE_CHECKING:
    from django.db.models.manager import Manager


class Library(models.Model):
    """Библиотека — точка хранения физических копий книг с ограничением вместимости."""

    name = models.CharField(max_length=200)
    address = models.CharField(max_length=500)
    capacity = models.PositiveIntegerField()

    if TYPE_CHECKING:
        copies: "Manager[BookCopy]"
        borrow_records: "Manager[BorrowRecord]"
        demands: "Manager[Demand]"
        transfers_out: "Manager[RedistributionAction]"
        transfers_in: "Manager[RedistributionAction]"
        requests: "Manager[BookRequest]"

    class Meta:
        verbose_name = "Библиотека"
        verbose_name_plural = "Библиотеки"

    def __str__(self) -> str:
        """Возвращает название библиотеки."""
        return str(self.name)

    @property
    def current_stock(self):
        """Количество копий, которые физически находятся в библиотеке прямо сейчас.

        Копии со статусом BORROWED не учитываются — они у читателей, не на полке.
        """
        return self.copies.exclude(status=BookCopy.Status.BORROWED).count()

    @property
    def available_capacity(self):
        """Сколько ещё копий библиотека может принять без превышения вместимости."""
        return self.capacity - self.current_stock


class Book(models.Model):
    """Логическая единица — книга как произведение, не физическая копия.

    Один экземпляр Book может иметь множество физических копий (BookCopy),
    распределённых по разным библиотекам.
    """

    class Genre(models.TextChoices):
        """Жанр книги — используется для фильтрации и аналитики спроса по категориям."""

        FICTION = "fiction", "Художественная"
        NON_FICTION = "non_fiction", "Нехудожественная"
        SCIENCE = "science", "Наука"
        HISTORY = "history", "История"
        CHILDREN = "children", "Детская"
        OTHER = "other", "Прочее"

    title = models.CharField(max_length=300)
    author = models.CharField(max_length=200)
    isbn = models.CharField(max_length=20, unique=True)
    genre = models.CharField(max_length=20, choices=Genre.choices, default=Genre.OTHER)

    if TYPE_CHECKING:
        copies: "Manager[BookCopy]"
        demands: "Manager[Demand]"
        redistribution_actions: "Manager[RedistributionAction]"
        requests: "Manager[BookRequest]"

        def get_genre_display(self) -> str: ...

    class Meta:
        verbose_name = "Книга"
        verbose_name_plural = "Книги"

    def __str__(self) -> str:
        """Возвращает название и автора книги."""
        return f"{self.title} / {self.author}"


class BookCopy(models.Model):
    """Физическая копия книги — именно копии хранятся в библиотеках и перемещаются между ними.

    Одна книга (Book) может существовать в нескольких экземплярах (BookCopy),
    каждый из которых в каждый момент находится в одной библиотеке или в пути.
    """

    class Status(models.TextChoices):
        """Жизненный цикл физической копии книги."""

        AVAILABLE = "available", "Доступна"
        BORROWED = "borrowed", "Выдана читателю"
        IN_TRANSIT = "in_transit", "В пути (перемещение между библиотеками)"

    book = models.ForeignKey(Book, on_delete=models.CASCADE, related_name="copies")
    # null когда копия IN_TRANSIT и временно не привязана ни к одной библиотеке
    library = models.ForeignKey(
        Library,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="copies",
    )
    status = models.CharField(
        max_length=20, choices=Status.choices, default=Status.AVAILABLE
    )

    if TYPE_CHECKING:
        borrow_records: "Manager[BorrowRecord]"

        def get_status_display(self) -> str: ...

    class Meta:
        verbose_name = "Экземпляр книги"
        verbose_name_plural = "Экземпляры книг"

    def __str__(self) -> str:
        """Возвращает название книги, статус копии и текущую библиотеку."""
        return f"{self.book.title} [{self.get_status_display()}] @ {self.library}"


class BorrowRecord(models.Model):
    """Факт выдачи физической копии читателю — сырые данные для расчёта спроса.

    Поле library денормализовано: фиксируем библиотеку в момент выдачи,
    чтобы не терять историю после возможного перемещения копии.
    """

    book_copy = models.ForeignKey(
        BookCopy, on_delete=models.CASCADE, related_name="borrow_records"
    )
    library = models.ForeignKey(
        Library, on_delete=models.CASCADE, related_name="borrow_records"
    )
    borrowed_at = models.DateTimeField(auto_now_add=True)
    # null означает, что книга ещё не возвращена
    returned_at = models.DateTimeField(null=True, blank=True)

    if TYPE_CHECKING:
        library_id: int

    class Meta:
        verbose_name = "Запись о выдаче"
        verbose_name_plural = "Записи о выдачах"
        indexes = [
            # Покрывает основной запрос при расчёте спроса: library + диапазон дат
            models.Index(fields=["library", "borrowed_at"]),
        ]

    def __str__(self) -> str:
        """Возвращает название книги, библиотеку и статус выдачи."""
        status = "активна" if self.returned_at is None else "возвращена"
        return f"{self.book_copy.book.title} в {self.library.name} ({status})"


class Demand(models.Model):
    """Агрегированный спрос на конкретную книгу в конкретной библиотеке.

    Пересчитывается периодически на основе BorrowRecord и BookRequest.
    Является ключевой сущностью при принятии решений о перераспределении:
    копии направляются туда, где score выше, а не просто туда, где их нет.

    score — взвешенный показатель: недавние выдачи имеют больший вес, чем давние.
    Заявки на отсутствующие книги также добавляют вес (с коэффициентом 0.5).
    """

    book = models.ForeignKey(Book, on_delete=models.CASCADE, related_name="demands")
    library = models.ForeignKey(
        Library, on_delete=models.CASCADE, related_name="demands"
    )
    borrow_count = models.PositiveIntegerField(default=0)
    request_count = models.PositiveIntegerField(default=0)
    score = models.FloatField(default=0.0)
    period_days = models.PositiveIntegerField(default=90)
    calculated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Спрос"
        verbose_name_plural = "Спрос"
        unique_together = ("book", "library")
        indexes = [
            # Покрывает выборку книг с наибольшим спросом в конкретной библиотеке
            models.Index(fields=["library", "score"]),
        ]

    def __str__(self) -> str:
        """Возвращает книгу, библиотеку и текущий показатель спроса."""
        return f"Спрос: {self.book.title} в {self.library.name} (score={self.score:.2f})"


class RedistributionPlan(models.Model):
    """Один план перераспределения — набор предложений по перемещению копий между библиотеками.

    Проходит через статусы: DRAFT → APPROVED → IN_PROGRESS → COMPLETED.
    Создаётся алгоритмом автоматически, утверждается и исполняется оператором.
    """

    class Status(models.TextChoices):
        """Жизненный цикл плана перераспределения."""

        DRAFT = "draft", "Черновик"
        APPROVED = "approved", "Утверждён"
        IN_PROGRESS = "in_progress", "Выполняется"
        COMPLETED = "completed", "Выполнен"

    created_at = models.DateTimeField(auto_now_add=True)
    status = models.CharField(
        max_length=20, choices=Status.choices, default=Status.DRAFT
    )
    notes = models.TextField(blank=True)

    if TYPE_CHECKING:
        actions: "Manager[RedistributionAction]"

        def get_status_display(self) -> str: ...

    class Meta:
        verbose_name = "План перераспределения"
        verbose_name_plural = "Планы перераспределения"

    def __str__(self) -> str:
        """Возвращает номер плана, дату создания и текущий статус."""
        return f"План #{self.pk} от {self.created_at:%d.%m.%Y} [{self.get_status_display()}]"


class RedistributionAction(models.Model):
    """Конкретное перемещение в рамках плана: N копий книги X из библиотеки A в библиотеку B.

    Поле reason обязательно — система должна объяснять каждое своё решение,
    чтобы оператор мог оценить его обоснованность перед исполнением.
    """

    class Status(models.TextChoices):
        """Статус исполнения конкретного перемещения."""

        PENDING = "pending", "Ожидает"
        COMPLETED = "completed", "Выполнено"

    plan = models.ForeignKey(
        RedistributionPlan, on_delete=models.CASCADE, related_name="actions"
    )
    book = models.ForeignKey(
        Book, on_delete=models.CASCADE, related_name="redistribution_actions"
    )
    from_library = models.ForeignKey(
        Library, on_delete=models.CASCADE, related_name="transfers_out"
    )
    to_library = models.ForeignKey(
        Library, on_delete=models.CASCADE, related_name="transfers_in"
    )
    quantity = models.PositiveIntegerField()
    reason = models.TextField()
    status = models.CharField(
        max_length=20, choices=Status.choices, default=Status.PENDING
    )

    if TYPE_CHECKING:
        plan_id: int
        from_library_id: int
        to_library_id: int
        def get_status_display(self) -> str: ...

    class Meta:
        verbose_name = "Действие перераспределения"
        verbose_name_plural = "Действия перераспределения"

    def clean(self):
        """Проверяет, что источник и получатель — разные библиотеки."""
        if self.from_library == self.to_library:
            raise ValidationError(
                "Библиотека-источник и библиотека-получатель не могут совпадать."
            )

    def __str__(self) -> str:
        """Возвращает книгу, количество копий и направление перемещения."""
        return (
            f"{self.book.title}: {self.quantity} шт. "
            f"{self.from_library.name} → {self.to_library.name}"
        )


class BookRequest(models.Model):
    """Заявка читателя на книгу, отсутствующую в данной библиотеке.

    Регистрируется оператором когда читатель запрашивает книгу, которой нет в наличии.
    Учитывается при расчёте спроса: заявки сигнализируют о неудовлетворённом спросе
    и помогают алгоритму направить копии туда, где их ждут.
    """

    book = models.ForeignKey(Book, on_delete=models.CASCADE, related_name="requests")
    library = models.ForeignKey(Library, on_delete=models.CASCADE, related_name="requests")
    requested_at = models.DateTimeField(auto_now_add=True)
    fulfilled = models.BooleanField(default=False)

    if TYPE_CHECKING:
        library_id: int

    class Meta:
        verbose_name = "Заявка на книгу"
        verbose_name_plural = "Заявки на книги"
        indexes = [
            models.Index(fields=["library", "requested_at"]),
        ]

    def __str__(self) -> str:
        """Возвращает название книги и библиотеку."""
        status = "выполнена" if self.fulfilled else "ожидает"
        return f"Заявка: «{self.book.title}» в {self.library.name} ({status})"


class UserProfile(models.Model):
    """Профиль пользователя системы: роль и привязка к библиотеке.

    Владелец (OWNER) имеет доступ ко всей сети библиотек.
    Администратор (LIBRARY_ADMIN) видит и управляет только своей библиотекой.
    """

    class Role(models.TextChoices):
        """Роль пользователя в системе."""

        OWNER = "owner", "Владелец сети"
        LIBRARY_ADMIN = "library_admin", "Администратор библиотеки"

    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="profile")
    role = models.CharField(max_length=20, choices=Role.choices, default=Role.LIBRARY_ADMIN)
    library = models.ForeignKey(
        Library,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="admins",
        help_text="Обязательно для администратора библиотеки. Пусто для владельца.",
    )

    if TYPE_CHECKING:
        library_id: int | None
        def get_role_display(self) -> str: ...

    class Meta:
        verbose_name = "Профиль пользователя"
        verbose_name_plural = "Профили пользователей"

    def is_owner(self) -> bool:
        """Возвращает True если пользователь — владелец сети."""
        return self.role == self.Role.OWNER

    def __str__(self) -> str:
        """Возвращает имя пользователя, роль и библиотеку."""
        lib = f" — {self.library.name}" if self.library else ""
        return f"{self.user.username} ({self.get_role_display()}{lib})"
