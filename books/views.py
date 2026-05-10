"""Views бизнес-интерфейса: дашборд, планы перераспределения, выдачи, заявки."""

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import AbstractUser
from django.db.models import Count, Q
from django.http import HttpResponse, HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from books.models import (
    Book,
    BookCopy,
    BookRequest,
    BorrowRecord,
    Library,
    RedistributionAction,
    RedistributionPlan,
    UserProfile,
)
from books.services.demand import calculate_demand
from books.services.excel_export import build_plan_workbook
from books.services.redistribution import build_redistribution_plan
from books.utils import get_or_create_profile as _profile

User: type[AbstractUser] = get_user_model()  # type: ignore[assignment]


@login_required
def dashboard(request):
    """Главная страница: обзор состояния сети библиотек."""
    prof = _profile(request)
    libs_qs = Library.objects.order_by("name")
    if not prof.is_owner() and prof.library:
        libs_qs = libs_qs.filter(pk=prof.library_id)

    library_stats = []
    for lib in libs_qs:
        stock = lib.current_stock
        utilization = round(stock / lib.capacity * 100) if lib.capacity else 0
        library_stats.append({
            "library": lib,
            "stock": stock,
            "utilization": utilization,
            "available": lib.available_capacity,
        })

    stats = {
        "libraries": Library.objects.count(),
        "books": Book.objects.count(),
        "copies": BookCopy.objects.count(),
        "active_borrows": BorrowRecord.objects.filter(returned_at__isnull=True).count(),
        "plans": RedistributionPlan.objects.count(),
        "open_requests": BookRequest.objects.filter(fulfilled=False).count(),
    }

    latest_plan = RedistributionPlan.objects.order_by("-created_at").first()

    return render(request, "books/dashboard.html", {
        "library_stats": library_stats,
        "stats": stats,
        "latest_plan": latest_plan,
    })


@login_required
def plan_list(request):
    """Список всех планов перераспределения."""
    plans = RedistributionPlan.objects.annotate(
        action_count=Count("actions")
    ).order_by("-created_at")
    return render(request, "books/plan_list.html", {"plans": plans})


@login_required
def plan_detail(request, pk):
    """Детали плана: все перемещения, сгруппированные по книгам."""
    plan = get_object_or_404(RedistributionPlan, pk=pk)
    actions = (
        plan.actions
        .select_related("book", "from_library", "to_library")
        .order_by("book__title", "from_library__name")
    )

    grouped: dict = {}
    total_copies = 0
    for action in actions:
        key = action.book.pk
        if key not in grouped:
            grouped[key] = {"book": action.book, "actions": []}
        grouped[key]["actions"].append(action)
        total_copies += action.quantity

    prof = _profile(request)
    return render(request, "books/plan_detail.html", {
        "plan": plan,
        "grouped_actions": list(grouped.values()),
        "total_copies": total_copies,
        "user_library_id": prof.library_id if not prof.is_owner() else None,
    })


@login_required
@require_POST
def generate_plan(request):
    """Пересчитывает спрос и создаёт новый план. Только для владельца."""
    if not _profile(request).is_owner():
        return HttpResponseForbidden("Только владелец сети может строить планы.")
    period = int(request.POST.get("period", 90))
    notes = request.POST.get("notes", "")
    calculate_demand(period_days=period)
    plan = build_redistribution_plan(notes=notes)
    return redirect("plan_detail", pk=plan.pk)


@login_required
@require_POST
def complete_action(request, pk):
    """Отмечает действие плана выполненным и физически перемещает копии."""
    action = get_object_or_404(RedistributionAction, pk=pk)
    prof = _profile(request)

    if not prof.is_owner() and action.from_library_id != prof.library_id:
        return HttpResponseForbidden("Вы можете выполнять только перемещения из своей библиотеки.")

    if action.status != RedistributionAction.Status.PENDING:
        return redirect("plan_detail", pk=action.plan_id)

    copy_ids = list(
        BookCopy.objects
        .filter(
            book=action.book,
            library=action.from_library,
            status=BookCopy.Status.AVAILABLE,
        )
        .values_list("id", flat=True)[:action.quantity]
    )
    BookCopy.objects.filter(id__in=copy_ids).update(library=action.to_library)

    action.status = RedistributionAction.Status.COMPLETED
    action.save(update_fields=["status"])

    plan = action.plan
    still_pending = plan.actions.filter(status=RedistributionAction.Status.PENDING).exists()
    if not still_pending:
        plan.status = RedistributionPlan.Status.COMPLETED
    elif plan.status in (RedistributionPlan.Status.DRAFT, RedistributionPlan.Status.APPROVED):
        plan.status = RedistributionPlan.Status.IN_PROGRESS
    plan.save(update_fields=["status"])

    return redirect("plan_detail", pk=plan.pk)


@login_required
def borrows(request):
    """Активные выдачи и форма выдачи книги читателю."""
    prof = _profile(request)
    qs = (
        BorrowRecord.objects
        .filter(returned_at__isnull=True)
        .select_related("book_copy__book", "library")
        .order_by("-borrowed_at")
    )
    if not prof.is_owner() and prof.library:
        qs = qs.filter(library=prof.library)

    libraries = (
        Library.objects.filter(pk=prof.library_id)
        if not prof.is_owner()
        else Library.objects.order_by("name")
    )
    books = Book.objects.order_by("title")
    return render(request, "books/borrows.html", {
        "active_borrows": qs,
        "libraries": libraries,
        "books": books,
    })


@login_required
@require_POST
def borrow_book(request):
    """Создаёт запись о выдаче книги читателю."""
    prof = _profile(request)
    library = get_object_or_404(Library, pk=request.POST.get("library"))

    if not prof.is_owner() and library.pk != prof.library_id:
        return HttpResponseForbidden()

    book = get_object_or_404(Book, pk=request.POST.get("book"))
    copy = (
        BookCopy.objects
        .filter(book=book, library=library, status=BookCopy.Status.AVAILABLE)
        .first()
    )

    if copy is None:
        messages.warning(
            request,
            f"Нет доступных экземпляров «{book.title}» в «{library.name}». "
            "Зарегистрируйте заявку.",
        )
        return redirect("borrows")

    BorrowRecord.objects.create(book_copy=copy, library=library)
    copy.status = BookCopy.Status.BORROWED
    copy.save(update_fields=["status"])
    return redirect("borrows")


@login_required
@require_POST
def return_book(request, pk):
    """Отмечает книгу как возвращённую читателем."""
    record = get_object_or_404(BorrowRecord, pk=pk, returned_at__isnull=True)
    prof = _profile(request)

    if not prof.is_owner() and record.library_id != prof.library_id:
        return HttpResponseForbidden()

    record.returned_at = timezone.now()
    record.save(update_fields=["returned_at"])
    copy = record.book_copy
    copy.status = BookCopy.Status.AVAILABLE
    copy.save(update_fields=["status"])
    return redirect("borrows")


@login_required
def requests_list(request):
    """Список заявок на книги, отсутствующие в библиотеках."""
    prof = _profile(request)
    qs = (
        BookRequest.objects
        .filter(fulfilled=False)
        .select_related("book", "library")
        .order_by("-requested_at")
    )
    if not prof.is_owner() and prof.library:
        qs = qs.filter(library=prof.library)

    libraries = (
        Library.objects.filter(pk=prof.library_id)
        if not prof.is_owner()
        else Library.objects.order_by("name")
    )
    books = Book.objects.order_by("title")
    return render(request, "books/requests.html", {
        "open_requests": qs,
        "libraries": libraries,
        "books": books,
    })


@login_required
@require_POST
def add_request(request):
    """Регистрирует заявку читателя на книгу."""
    prof = _profile(request)
    library = get_object_or_404(Library, pk=request.POST.get("library"))

    if not prof.is_owner() and library.pk != prof.library_id:
        return HttpResponseForbidden()

    book = get_object_or_404(Book, pk=request.POST.get("book"))
    BookRequest.objects.create(book=book, library=library)
    messages.success(request, f"Заявка на «{book.title}» зарегистрирована.")
    return redirect("requests_list")


@login_required
def users_list(request):
    """Список пользователей системы. Только для владельца."""
    if not _profile(request).is_owner():
        return HttpResponseForbidden()

    users = (
        User.objects
        .select_related("profile__library")
        .order_by("username")
    )
    libraries = Library.objects.order_by("name")
    roles = UserProfile.Role.choices
    return render(request, "books/users.html", {
        "users": users,
        "libraries": libraries,
        "roles": roles,
    })


@login_required
@require_POST
def user_create(request):
    """Создаёт нового пользователя с профилем. Только для владельца."""
    if not _profile(request).is_owner():
        return HttpResponseForbidden()

    username = request.POST.get("username", "").strip()
    password = request.POST.get("password", "").strip()
    first_name = request.POST.get("first_name", "").strip()
    last_name = request.POST.get("last_name", "").strip()
    role = request.POST.get("role", UserProfile.Role.LIBRARY_ADMIN)
    library_id = request.POST.get("library") or None

    if not username or not password:
        messages.warning(request, "Логин и пароль обязательны.")
        return redirect("users_list")

    if User.objects.filter(username=username).exists():
        messages.warning(request, f"Пользователь «{username}» уже существует.")
        return redirect("users_list")

    library = get_object_or_404(Library, pk=library_id) if library_id else None
    if role == UserProfile.Role.LIBRARY_ADMIN and library is None:
        messages.warning(request, "Администратору библиотеки необходимо указать библиотеку.")
        return redirect("users_list")

    user = User.objects.create_user(
        username=username,
        password=password,
        first_name=first_name,
        last_name=last_name,
    )
    UserProfile.objects.create(user=user, role=role, library=library)
    messages.success(request, f"Пользователь «{username}» создан.")
    return redirect("users_list")


@login_required
@require_POST
def user_delete(request, pk):
    """Удаляет пользователя. Нельзя удалить себя."""
    if not _profile(request).is_owner():
        return HttpResponseForbidden()

    user = get_object_or_404(User, pk=pk)
    if user == request.user:
        messages.warning(request, "Нельзя удалить свою учётную запись.")
        return redirect("users_list")

    username = user.username
    user.delete()
    messages.success(request, f"Пользователь «{username}» удалён.")
    return redirect("users_list")


@login_required
@require_POST
def plan_delete(request, pk):
    """Удаляет план перераспределения. Только для владельца."""
    if not _profile(request).is_owner():
        return HttpResponseForbidden()

    plan = get_object_or_404(RedistributionPlan, pk=pk)
    plan_id = plan.pk
    plan.delete()
    messages.success(request, f"План #{plan_id} удалён.")
    return redirect("plan_list")


@login_required
@require_POST
def plan_complete_all(request, pk):
    """Выполняет все доступные действия плана за один раз."""
    plan = get_object_or_404(RedistributionPlan, pk=pk)
    prof = _profile(request)

    actions = plan.actions.filter(
        status=RedistributionAction.Status.PENDING
    ).select_related("book", "from_library", "to_library")

    if not prof.is_owner():
        actions = actions.filter(from_library_id=prof.library_id)

    completed = 0
    for action in actions:
        copy_ids = list(
            BookCopy.objects
            .filter(
                book=action.book,
                library=action.from_library,
                status=BookCopy.Status.AVAILABLE,
            )
            .values_list("id", flat=True)[:action.quantity]
        )
        BookCopy.objects.filter(id__in=copy_ids).update(library=action.to_library)
        action.status = RedistributionAction.Status.COMPLETED
        action.save(update_fields=["status"])
        completed += 1

    if completed:
        still_pending = plan.actions.filter(status=RedistributionAction.Status.PENDING).exists()
        if not still_pending:
            plan.status = RedistributionPlan.Status.COMPLETED
        else:
            plan.status = RedistributionPlan.Status.IN_PROGRESS
        plan.save(update_fields=["status"])
        messages.success(request, f"Выполнено {completed} перемещений.")
    else:
        messages.info(request, "Нет доступных перемещений для выполнения.")

    return redirect("plan_detail", pk=plan.pk)


@login_required
def plan_export_excel(request, pk):
    """Скачивает план перераспределения в формате Excel с форматированием."""
    plan = get_object_or_404(RedistributionPlan, pk=pk)
    buf = build_plan_workbook(plan)
    response = HttpResponse(
        buf.read(),
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    response["Content-Disposition"] = f'attachment; filename="plan_{plan.pk}.xlsx"'
    return response


@login_required
def book_catalog(request):
    """Каталог всех книг с общим количеством экземпляров по библиотекам."""
    books = (
        Book.objects
        .annotate(
            total_copies=Count("copies"),
            available_copies=Count("copies", filter=Q(copies__status=BookCopy.Status.AVAILABLE)),
            borrowed_copies=Count("copies", filter=Q(copies__status=BookCopy.Status.BORROWED)),
        )
        .order_by("title")
    )
    return render(request, "books/book_catalog.html", {
        "books": books,
        "genres": Book.Genre.choices,
    })


@login_required
@require_POST
def book_create(request):
    """Создаёт новую книгу в каталоге, опционально добавляет экземпляры в библиотеку."""
    title = request.POST.get("title", "").strip()
    author = request.POST.get("author", "").strip()
    isbn = request.POST.get("isbn", "").strip()
    genre = request.POST.get("genre", Book.Genre.OTHER)

    if not title or not author or not isbn:
        messages.warning(request, "Заполните все обязательные поля: название, автор, ISBN.")
        return redirect(request.POST.get("back", "book_catalog"))

    if Book.objects.filter(isbn=isbn).exists():
        messages.warning(request, f"Книга с ISBN «{isbn}» уже есть в каталоге.")
        return redirect(request.POST.get("back", "book_catalog"))

    book = Book.objects.create(title=title, author=author, isbn=isbn, genre=genre)

    library_id = request.POST.get("library")
    quantity = int(request.POST.get("quantity", 0) or 0)
    if library_id and quantity > 0:
        library = get_object_or_404(Library, pk=library_id)
        prof = _profile(request)
        if not prof.is_owner() and library.pk != prof.library_id:
            return HttpResponseForbidden()
        BookCopy.objects.bulk_create([
            BookCopy(book=book, library=library, status=BookCopy.Status.AVAILABLE)
            for _ in range(min(quantity, 100))
        ])
        messages.success(
            request,
            f"Книга «{book.title}» добавлена в каталог, {quantity} экз. — в «{library.name}».",
        )
        return redirect("library_detail", pk=library_id)

    messages.success(request, f"Книга «{book.title}» добавлена в каталог.")
    return redirect("book_catalog")


@login_required
def library_detail(request, pk):
    """Инвентарь конкретной библиотеки: все книги с количеством экземпляров."""
    library = get_object_or_404(Library, pk=pk)
    prof = _profile(request)

    if not prof.is_owner() and library.pk != prof.library_id:
        return HttpResponseForbidden()

    inventory = (
        BookCopy.objects
        .filter(library=library)
        .values("book_id", "book__title", "book__author", "book__genre")
        .annotate(
            total=Count("id"),
            available=Count("id", filter=Q(status=BookCopy.Status.AVAILABLE)),
            borrowed=Count("id", filter=Q(status=BookCopy.Status.BORROWED)),
            in_transit=Count("id", filter=Q(status=BookCopy.Status.IN_TRANSIT)),
        )
        .order_by("book__title")
    )

    all_books = Book.objects.order_by("title")

    return render(request, "books/library_detail.html", {
        "library": library,
        "inventory": inventory,
        "all_books": all_books,
        "genres": Book.Genre.choices,
    })


@login_required
@require_POST
def library_add_copies(request, pk):
    """Добавляет новые экземпляры книги в библиотеку."""
    library = get_object_or_404(Library, pk=pk)
    prof = _profile(request)

    if not prof.is_owner() and library.pk != prof.library_id:
        return HttpResponseForbidden()

    book = get_object_or_404(Book, pk=request.POST.get("book"))
    quantity = min(max(int(request.POST.get("quantity", 1)), 1), 100)

    BookCopy.objects.bulk_create([
        BookCopy(book=book, library=library, status=BookCopy.Status.AVAILABLE)
        for _ in range(quantity)
    ])
    messages.success(request, f"Добавлено {quantity} экз. «{book.title}».")
    return redirect("library_detail", pk=pk)


@login_required
@require_POST
def library_remove_copies(request, pk):
    """Списывает доступные экземпляры книги из библиотеки."""
    library = get_object_or_404(Library, pk=pk)
    prof = _profile(request)

    if not prof.is_owner() and library.pk != prof.library_id:
        return HttpResponseForbidden()

    book = get_object_or_404(Book, pk=request.POST.get("book"))
    quantity = min(max(int(request.POST.get("quantity", 1)), 1), 100)

    copy_ids = list(
        BookCopy.objects
        .filter(book=book, library=library, status=BookCopy.Status.AVAILABLE)
        .values_list("id", flat=True)[:quantity]
    )

    if not copy_ids:
        messages.warning(request, f"Нет доступных экземпляров «{book.title}» для списания.")
        return redirect("library_detail", pk=pk)

    removed = len(copy_ids)
    BookCopy.objects.filter(id__in=copy_ids).delete()
    messages.success(request, f"Списано {removed} экз. «{book.title}».")
    return redirect("library_detail", pk=pk)


@login_required
@require_POST
def fulfill_request(request, pk):
    """Отмечает заявку как выполненную."""
    book_request = get_object_or_404(BookRequest, pk=pk)
    prof = _profile(request)

    if not prof.is_owner() and book_request.library_id != prof.library_id:
        return HttpResponseForbidden()

    book_request.fulfilled = True
    book_request.save(update_fields=["fulfilled"])
    return redirect("requests_list")
