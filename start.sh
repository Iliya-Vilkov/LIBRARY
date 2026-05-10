#!/usr/bin/env bash
set -e

echo ""
echo "  =========================================="
echo "    Библиотечная Сеть - Запуск системы"
echo "  =========================================="
echo ""

cd "$(dirname "$0")"

# Создать виртуальное окружение если его нет
if [ ! -f "venv/Scripts/activate" ] && [ ! -f "venv/bin/activate" ]; then
    echo "[0/4] Создание виртуального окружения..."
    python -m venv venv
fi

# Активировать окружение
if [ -f "venv/Scripts/activate" ]; then
    source venv/Scripts/activate      # Git Bash / Windows
elif [ -f "venv/bin/activate" ]; then
    source venv/bin/activate          # Linux / Mac
fi

# Установить / обновить зависимости
echo "[1/4] Установка зависимостей..."
pip install -r requirements.txt --quiet

# Создать .env если его нет
if [ ! -f ".env" ]; then
    echo "[2/4] Создание .env из примера..."
    cp .env.example .env
    SECRET=$(python -c "from django.core.management.utils import get_random_secret_key; print(get_random_secret_key())")
    if [[ "$OSTYPE" == "darwin"* ]]; then
        sed -i '' "s|SECRET_KEY=.*|SECRET_KEY=$SECRET|" .env
    else
        sed -i "s|SECRET_KEY=.*|SECRET_KEY=$SECRET|" .env
    fi
    echo "      .env создан, SECRET_KEY сгенерирован автоматически."
else
    echo "[2/4] .env найден, пропускаем."
fi

echo "[3/4] Применение миграций..."
python manage.py migrate --no-input

echo "[4/4] Проверка тестовых данных..."
if python manage.py shell -c \
    "from books.models import BookCopy; import sys; sys.exit(0 if BookCopy.objects.exists() else 1)" \
    2>/dev/null; then
    echo "      Данные уже загружены, пропускаем."
else
    echo "      Загрузка тестовых данных..."
    python manage.py seed_data
fi

echo ""
echo "  Откройте браузер: http://127.0.0.1:8000"
echo "  Для остановки: Ctrl+C"
echo ""

# Открыть браузер в фоне
if command -v xdg-open &>/dev/null; then
    xdg-open "http://127.0.0.1:8000" &
elif command -v open &>/dev/null; then
    open "http://127.0.0.1:8000" &
elif command -v start &>/dev/null; then
    start "" "http://127.0.0.1:8000" &
fi

python manage.py runserver
