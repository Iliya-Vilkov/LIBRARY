"""URL-маршруты бизнес-интерфейса приложения books."""

from django.urls import path

from books import views

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    # Управление пользователями (только владелец)
    path("users/", views.users_list, name="users_list"),
    path("users/new/", views.user_create, name="user_create"),
    path("users/<int:pk>/delete/", views.user_delete, name="user_delete"),
    # Каталог книг
    path("books/", views.book_catalog, name="book_catalog"),
    path("books/new/", views.book_create, name="book_create"),
    # Планы перераспределения
    path("plans/", views.plan_list, name="plan_list"),
    path("plans/<int:pk>/", views.plan_detail, name="plan_detail"),
    path("plans/<int:pk>/delete/", views.plan_delete, name="plan_delete"),
    path("plans/<int:pk>/complete-all/", views.plan_complete_all, name="plan_complete_all"),
    path("plans/<int:pk>/export/", views.plan_export_excel, name="plan_export_excel"),
    path("plans/generate/", views.generate_plan, name="generate_plan"),
    path("actions/<int:pk>/complete/", views.complete_action, name="complete_action"),
    # Выдача и возврат книг
    path("borrows/", views.borrows, name="borrows"),
    path("borrows/new/", views.borrow_book, name="borrow_book"),
    path("borrows/<int:pk>/return/", views.return_book, name="return_book"),
    # Инвентарь библиотек
    path("libraries/<int:pk>/", views.library_detail, name="library_detail"),
    path("libraries/<int:pk>/add/", views.library_add_copies, name="library_add_copies"),
    path("libraries/<int:pk>/remove/", views.library_remove_copies, name="library_remove_copies"),
    # Заявки на отсутствующие книги
    path("requests/", views.requests_list, name="requests_list"),
    path("requests/new/", views.add_request, name="add_request"),
    path("requests/<int:pk>/fulfill/", views.fulfill_request, name="fulfill_request"),
]
