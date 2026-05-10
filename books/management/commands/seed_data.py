"""
Management-команда для генерации тестовых данных.

Создаёт сценарий с намеренным дисбалансом:
копии сосредоточены не там, где на них высокий спрос.
Именно это и должен исправить алгоритм перераспределения.

Использование:
    python manage.py seed_data
    python manage.py seed_data --clear   # сначала очистить БД
"""

import os
import random
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.utils import timezone

from books.models import Book, BookCopy, BorrowRecord, Library, UserProfile

User = get_user_model()


class Command(BaseCommand):
    """Генерирует тестовые данные: библиотеки, книги, копии и историю выдач."""

    help = "Заполняет базу данных тестовыми данными для демонстрации системы"

    LIBRARIES = [
        {"name": "Центральная",         "address": "ул. Ленина, 1",       "capacity": 500},
        {"name": "им. Пушкина",         "address": "пр. Мира, 14",        "capacity": 200},
        {"name": "Северная",            "address": "ул. Гагарина, 33",    "capacity": 150},
        {"name": "Детская",             "address": "ул. Садовая, 7",      "capacity": 180},
        {"name": "им. Толстого",        "address": "пер. Книжный, 2",     "capacity": 100},
        {"name": "Южная",               "address": "ул. Солнечная, 88",   "capacity": 250},
    ]

    BOOKS = [
        {"title": "Мастер и Маргарита", "author": "Булгаков М.А.",
         "isbn": "978-5-17-090800-3", "genre": Book.Genre.FICTION},
        {"title": "1984", "author": "Оруэлл Дж.",
         "isbn": "978-5-17-082428-3", "genre": Book.Genre.FICTION},
        {"title": "Три товарища", "author": "Ремарк Э.М.",
         "isbn": "978-5-17-076569-6", "genre": Book.Genre.FICTION},
        {"title": "Дюна", "author": "Херберт Ф.",
         "isbn": "978-5-17-099720-5", "genre": Book.Genre.FICTION},
        {"title": "Война и мир", "author": "Толстой Л.Н.",
         "isbn": "978-5-17-118080-9", "genre": Book.Genre.FICTION},
        {"title": "Преступление и наказание", "author": "Достоевский Ф.М.",
         "isbn": "978-5-17-118081-6", "genre": Book.Genre.FICTION},
        {"title": "Сапиенс", "author": "Харари Ю.Н.",
         "isbn": "978-5-17-099219-4", "genre": Book.Genre.NON_FICTION},
        {"title": "Атомные привычки", "author": "Клир Дж.",
         "isbn": "978-5-00169-028-1", "genre": Book.Genre.NON_FICTION},
        {"title": "Краткая история времени", "author": "Хокинг С.",
         "isbn": "978-5-17-082429-0", "genre": Book.Genre.SCIENCE},
        {"title": "Думай медленно, решай быстро", "author": "Канеман Д.",
         "isbn": "978-5-17-099220-0", "genre": Book.Genre.SCIENCE},
        {"title": "Маленький принц", "author": "Сент-Экзюпери А.",
         "isbn": "978-5-17-082430-6", "genre": Book.Genre.CHILDREN},
        {"title": "Гарри Поттер и философский камень", "author": "Роулинг Дж.К.",
         "isbn": "978-5-389-07435-4", "genre": Book.Genre.CHILDREN},
    ]

    # Веса спроса: насколько часто берут книгу [i] в библиотеке [j].
    # Строки — книги в том же порядке, что BOOKS.
    # Столбцы — библиотеки: Центральная, Пушкина, Северная, Детская, Толстого, Южная.
    DEMAND_WEIGHTS = [
        #  Цент  Пушк  Сев   Дет   Толст  Юж
        [  9,    8,    2,    1,    2,     3  ],  # Мастер и Маргарита
        [  2,    3,    9,    1,    3,     8  ],  # 1984
        [  3,    9,    4,    1,    2,     8  ],  # Три товарища
        [  2,    3,    8,    1,    3,     4  ],  # Дюна
        [  8,    4,    3,    1,    9,     2  ],  # Война и мир
        [  5,    7,    3,    1,    6,     4  ],  # Преступление и наказание
        [  8,    4,    3,    1,    7,     5  ],  # Сапиенс
        [  6,    5,    7,    2,    5,     8  ],  # Атомные привычки
        [  9,    4,    3,    1,    5,     2  ],  # Краткая история времени
        [  7,    5,    3,    1,    6,     4  ],  # Думай медленно
        [  3,    7,    2,    9,    2,     3  ],  # Маленький принц
        [  2,    3,    1,    9,    1,     2  ],  # Гарри Поттер
    ]

    # Количество копий каждой книги по библиотекам — НАМЕРЕННО инвертировано
    # относительно спроса, чтобы создать дисбаланс для перераспределения.
    # Строки — книги, столбцы — библиотеки (тот же порядок).
    COPY_DISTRIBUTION = [
        #  Цент  Пушк  Сев   Дет   Толст  Юж
        [1, 1, 5, 3, 4, 1],  # Мастер и Маргарита (спрос Центр/Пушк, копии Сев/Толст)
        [5, 3, 1, 2, 1, 1],  # 1984 (спрос Сев/Юж, копии Центр)
        [2, 1, 3, 2, 3, 1],  # Три товарища (спрос Пушк/Юж, копии Сев/Толст)
        [3, 3, 1, 2, 2, 1],  # Дюна (спрос Сев, копии Центр/Пушк)
        [1, 3, 3, 2, 1, 3],  # Война и мир (спрос Центр/Толст, копии Пушк/Сев)
        [1, 1, 3, 2, 1, 4],  # Преступление и наказание
        [1, 3, 3, 2, 1, 2],  # Сапиенс (спрос Центр/Толст, копии Пушк/Сев)
        [2, 2, 1, 2, 2, 1],  # Атомные привычки
        [1, 3, 3, 2, 2, 3],  # Краткая история (спрос Центр, копии Пушк/Сев)
        [1, 2, 3, 2, 1, 3],  # Думай медленно
        [3, 1, 3, 1, 3, 3],  # Маленький принц (спрос Детск/Пушк, копии Центр/Сев)
        [3, 3, 3, 1, 3, 3],  # Гарри Поттер (спрос Детская, копии везде кроме неё)
    ]

    def add_arguments(self, parser):
        """Добавляет аргумент --clear для очистки БД перед заполнением."""
        parser.add_argument(
            "--clear",
            action="store_true",
            help="Удалить все существующие данные перед заполнением",
        )

    def handle(self, *args, **options):
        """Точка входа команды."""
        if options["clear"]:
            self._clear_data()

        random.seed(42)

        libraries = self._create_libraries()
        books = self._create_books()
        copies_map = self._create_copies(books, libraries)
        self._create_borrow_records(books, libraries, copies_map)
        self._create_demo_users(libraries)

        self.stdout.write(self.style.SUCCESS("\nГотово! Тестовые данные созданы."))
        self._print_summary(libraries, books)

    def _clear_data(self):
        """Удаляет все данные из таблиц приложения."""
        self.stdout.write("Очистка базы данных...")
        BorrowRecord.objects.all().delete()
        BookCopy.objects.all().delete()
        Book.objects.all().delete()
        Library.objects.all().delete()
        self.stdout.write(self.style.WARNING("  База очищена."))

    def _create_libraries(self):
        """Создаёт библиотеки и возвращает список в том же порядке, что LIBRARIES."""
        self.stdout.write("\nСоздание библиотек...")
        libraries = []
        for data in self.LIBRARIES:
            lib, created = Library.objects.get_or_create(
                name=data["name"],
                defaults={"address": data["address"], "capacity": data["capacity"]},
            )
            status = "создана" if created else "уже существует"
            self.stdout.write(f"  {lib.name} ({status})")
            libraries.append(lib)
        return libraries

    def _create_books(self):
        """Создаёт книги и возвращает список в том же порядке, что BOOKS."""
        self.stdout.write("\nСоздание книг...")
        books = []
        for data in self.BOOKS:
            book, created = Book.objects.get_or_create(
                isbn=data["isbn"],
                defaults={
                    "title": data["title"],
                    "author": data["author"],
                    "genre": data["genre"],
                },
            )
            status = "создана" if created else "уже существует"
            self.stdout.write(f"  «{book.title}» ({status})")
            books.append(book)
        return books

    def _create_copies(self, books, libraries):
        """Создаёт физические копии по матрице COPY_DISTRIBUTION.

        Возвращает словарь {(book_idx, library_idx): [BookCopy, ...]}.
        """
        self.stdout.write("\nРаспределение копий...")
        copies_map: dict[tuple[int, int], list[BookCopy]] = {}

        for b_idx, book in enumerate(books):
            for l_idx, library in enumerate(libraries):
                count = self.COPY_DISTRIBUTION[b_idx][l_idx]
                copies = []
                for _ in range(count):
                    copy = BookCopy.objects.create(
                        book=book,
                        library=library,
                        status=BookCopy.Status.AVAILABLE,
                    )
                    copies.append(copy)
                copies_map[(b_idx, l_idx)] = copies

            total = sum(self.COPY_DISTRIBUTION[b_idx])
            self.stdout.write(f"  «{book.title}» — {total} копий")

        return copies_map

    def _create_borrow_records(self, books, libraries, copies_map):
        """Создаёт историю выдач пропорционально матрице DEMAND_WEIGHTS."""
        self.stdout.write("\nГенерация истории выдач...")
        now = timezone.now()
        records_total = 0

        for b_idx, _ in enumerate(books):
            for l_idx, library in enumerate(libraries):
                weight = self.DEMAND_WEIGHTS[b_idx][l_idx]
                records_total += self._generate_borrows(
                    copies_map[(b_idx, l_idx)], weight, library, now
                )

        self.stdout.write(f"  Создано {records_total} записей о выдачах")

    def _generate_borrows(self, copies, weight, library, now) -> int:
        """Генерирует случайные выдачи для одной книги в одной библиотеке.

        Смещение к недавним датам (квадрат случайного числа) нужно чтобы
        score с экспоненциальным затуханием давал показательный результат.
        """
        if not copies:
            return 0
        n_borrows = weight * random.randint(3, 6)
        for _ in range(n_borrows):
            copy = random.choice(copies)
            days_ago = int((1 - random.random() ** 2) * 90)
            borrow_date = now - timedelta(days=days_ago)
            return_date = borrow_date + timedelta(days=random.randint(7, 21))
            if return_date > now:
                return_date = now - timedelta(hours=1)
            BorrowRecord.objects.create(
                book_copy=copy,
                library=library,
                borrowed_at=borrow_date,
                returned_at=return_date,
            )
        return n_borrows

    def _print_summary(self, libraries, books):
        """Выводит итоговую таблицу распределения копий по библиотекам."""
        self.stdout.write("\n" + "=" * 60)
        self.stdout.write("Текущее распределение копий (намеренный дисбаланс):")
        self.stdout.write("=" * 60)

        header = f"{'Книга':<35}" + "".join(f"{lib.name[:6]:>7}" for lib in libraries)
        self.stdout.write(header)
        self.stdout.write("-" * 60)

        for b_idx, title in enumerate(b.title for b in books):
            counts = self.COPY_DISTRIBUTION[b_idx]
            row = f"{title[:34]:<35}" + "".join(f"{c:>7}" for c in counts)
            self.stdout.write(row)

    def _create_demo_users(self, libraries: list) -> None:
        """Создаёт демо-аккаунты: владелец сети и два администратора библиотек."""
        self.stdout.write("\nСоздание демо-пользователей...")

        demo_password = os.getenv("SEED_DEMO_PASSWORD", "libnet2024")  # noqa: S105

        accounts = [
            {
                "username": os.getenv("SEED_OWNER_USERNAME", "owner"),
                "first_name": "Владелец",
                "last_name": "Сети",
                "role": UserProfile.Role.OWNER,
                "library": None,
            },
            {
                "username": os.getenv("SEED_ADMIN_CENTRAL_USERNAME", "admin_central"),
                "first_name": "Администратор",
                "last_name": "Центральной",
                "role": UserProfile.Role.LIBRARY_ADMIN,
                "library": libraries[0],  # Центральная
            },
            {
                "username": os.getenv("SEED_ADMIN_SOUTH_USERNAME", "admin_south"),
                "first_name": "Администратор",
                "last_name": "Южной",
                "role": UserProfile.Role.LIBRARY_ADMIN,
                "library": libraries[5],  # Южная
            },
        ]

        for acc in accounts:
            user, created = User.objects.get_or_create(
                username=acc["username"],
                defaults={
                    "first_name": acc["first_name"],
                    "last_name": acc["last_name"],
                },
            )
            if created:
                user.set_password(demo_password)
                user.save()

            UserProfile.objects.get_or_create(
                user=user,
                defaults={"role": acc["role"], "library": acc["library"]},
            )

            lib_label = f" ({acc['library'].name})" if acc["library"] else " (вся сеть)"
            status = "создан" if created else "уже существует"
            self.stdout.write(
                f"  {acc['username']} / {demo_password}{lib_label} — {status}"
            )
