"""Генерация Excel-отчётов для планов перераспределения."""

from io import BytesIO

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from books.models import RedistributionAction, RedistributionPlan

# Цветовые заливки
fill_header_title = PatternFill("solid", fgColor="1F4E79")
fill_header_cols  = PatternFill("solid", fgColor="2E75B6")
fill_done         = PatternFill("solid", fgColor="E2EFDA")
fill_pending      = PatternFill("solid", fgColor="FFF2CC")

COL_WIDTHS  = [32, 22, 22, 22, 8, 50, 14]
HEADERS     = ["Книга", "Автор", "Откуда", "Куда", "Кол-во", "Обоснование", "Статус"]
REASON_COL  = 6  # номер колонки «Обоснование» — единственная с переносом текста


def _write_title(ws, plan: RedistributionPlan) -> int:
    """Пишет строку-заголовок документа. Возвращает номер следующей свободной строки."""
    ws.merge_cells("A1:G1")
    cell = ws["A1"]
    cell.value = (
        f"План перераспределения #{plan.pk}  |  "
        f"{plan.created_at:%d.%m.%Y}  |  {plan.get_status_display()}"
    )
    cell.font = Font(bold=True, size=13, color="FFFFFF")
    cell.fill = fill_header_title
    cell.alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[1].height = 28

    if not plan.notes:
        return 2

    ws.merge_cells("A2:G2")
    note = ws["A2"]
    note.value = f"Примечание: {plan.notes}"
    note.font = Font(italic=True, color="595959")
    note.alignment = Alignment(horizontal="left", vertical="center", indent=1)
    ws.row_dimensions[2].height = 18
    return 3


def _write_column_headers(ws, row: int) -> None:
    """Пишет строку с названиями колонок."""
    for col, header in enumerate(HEADERS, start=1):
        cell = ws.cell(row=row, column=col, value=header)
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = fill_header_cols
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    ws.row_dimensions[row].height = 22


def _row_height(reason: str) -> float:
    """Вычисляет высоту строки исходя из длины текста обоснования."""
    reason_col_width = COL_WIDTHS[REASON_COL - 1]  # ширина колонки в символах
    lines = max(1, -(-len(reason) // reason_col_width))  # деление с округлением вверх
    return max(20, lines * 15)


def _write_action_row(ws, action: RedistributionAction) -> None:
    """Пишет одну строку данных."""
    row = ws.max_row + 1
    row_fill = fill_done if action.status == RedistributionAction.Status.COMPLETED else fill_pending
    values = [
        action.book.title,
        action.book.author,
        action.from_library.name,
        action.to_library.name,
        action.quantity,
        action.reason,
        action.get_status_display(),
    ]
    for col, value in enumerate(values, start=1):
        cell = ws.cell(row=row, column=col, value=value)
        cell.fill = row_fill
        cell.alignment = Alignment(vertical="center", wrap_text=col == REASON_COL)
    ws.row_dimensions[row].height = _row_height(action.reason)


def _write_actions(ws, actions, header_row: int) -> None:
    """Пишет строки перемещений, разделяя группы по книгам пустой строкой."""
    current_book = None
    for action in actions:
        if action.book.title != current_book:
            current_book = action.book.title
            if ws.max_row > header_row:
                separator_row = ws.max_row + 1
                ws.merge_cells(f"A{separator_row}:G{separator_row}")
                ws.row_dimensions[separator_row].height = 6
        _write_action_row(ws, action)


def _set_column_widths(ws) -> None:
    for col, width in enumerate(COL_WIDTHS, start=1):
        ws.column_dimensions[get_column_letter(col)].width = width


def build_plan_workbook(plan: RedistributionPlan) -> BytesIO:
    """Собирает Excel-книгу для плана и возвращает буфер с содержимым файла."""
    actions = (
        plan.actions
        .select_related("book", "from_library", "to_library")
        .order_by("book__title", "from_library__name")
    )

    wb = Workbook()
    ws = wb.active
    assert ws is not None  # новая книга всегда содержит один активный лист
    ws.title = f"План #{plan.pk}"

    header_row = _write_title(ws, plan)
    _write_column_headers(ws, header_row)
    _write_actions(ws, actions, header_row)
    _set_column_widths(ws)
    ws.freeze_panes = f"A{header_row + 1}"

    buf = BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf
