# Разработка и выпуск · этап 3

## Карта проекта

| Каталог | Назначение |
|---|---|
| `apps/api` | HTTP-запросы, разделение токенов, русские ответы |
| `apps/worker` | Чтение очереди PostgreSQL и публикация в Kafka |
| `packages/core` | Подключения, контекст магазина, получение векторов |
| `database`, `db` | Настройка ролей, ревизии Alembic, учебные данные и исходный SQL |
| `contracts`, `checks`, `tests` | Целевые контракты, сквозные и модульные проверки |
| `infrastructure/docker` | Сборка образов для сервиса и миграций |

## Первый запуск

Начните с [четырёх команд в README](../README.md). Для полной конфигурации выделите Docker ориентировочно 6 ГБ памяти и место под образы. Первая сборка и загрузка модели требуют сети. Для смены порта перед запуском задайте в PowerShell `$env:SHOP_PORT='18094'` и сохраните эту переменную для проверок.

Скрипт создаёт пять случайных значений в `.secrets` и сохраняет существующие. Защитите каталог правами своего пользователя. Не передавайте его вместе с проектом. Только API слушает порт хоста на 127.0.0.1. PostgreSQL 17 с pgvector, Redis, Kafka и Ollama доступны в сети Compose. Стенд рассчитан на доверенную машину разработчика. Внутренние соединения без TLS, Kafka работает с одним брокером в режиме KRaft.

### Запрос из PowerShell

```powershell
$port = if ($env:SHOP_PORT) { $env:SHOP_PORT } else { '8094' }
$base = "http://127.0.0.1:$port"
Invoke-RestMethod "$base/ready"
$headers = @{ Authorization = 'Bearer ' + (Get-Content .secrets/token -Raw).Trim() }
$json = '{"query":"Ноутбук","max_price_minor":12000000,"min_ram_gb":32,"max_weight_g":1600}'
$result = Invoke-RestMethod "$base/api/v1/search" -Method Post -Headers $headers -ContentType 'application/json' -Body ([Text.Encoding]::UTF8.GetBytes($json))
$result.items | Format-Table sku,title,price_minor,ram_gb,weight_g
```

Ожидаются «Север» за 114 900 ₽ и «Вектор» за 120 000 ₽. Цены передаются в копейках. Ограничения задаются отдельными полями. Извлечение фильтров из свободного текста пока не реализовано. Текущая схема доступна по `GET /openapi.json`. Файлы в contracts описывают также будущие операции.

### Ollama

```sh
docker compose up -d --wait ollama
docker compose exec -T ollama ollama pull all-minilm
docker compose run --rm --no-deps migrate python -m database.seed --ollama
python checks/compose_check.py
```

[Модель all-minilm](https://ollama.com/library/all-minilm) через [метод embed](https://docs.ollama.com/api/embed) выдаёт вектор для каждого названия и запроса. Код проверяет 384 координаты. Загрузчик вычисляет векторы до переключения версии. При недоступности активного кодировщика API вернёт 503. Чтобы вернуться к фиксированному вектору, повторите загрузку без флага. После смены модели пересчитайте каталог. Метка latest изменяема, перед сравнением качества зафиксируйте идентификатор через `docker compose exec -T ollama ollama list`. Этот сценарий проверяет интеграцию. Качество русскоязычного ранжирования и генерацию ответов предстоит оценивать отдельно.

## Схема и события

При старте migrate применяет ревизию 0001 с исходной схемой в выделенном кластере и 0002 с функцией регистрации событий. Затем настраивает права отдельных логинов API и обработчика. Не применяйте эти миграции в общей базе. Не редактируйте уже применённые SQL-файлы. Новые изменения оформляйте следующей ревизией.

```sh
docker compose run --rm --no-deps migrate alembic current --check-heads
docker compose run --rm --no-deps migrate alembic history
```

При откате на одноразовом стенде остановите api и worker, выполните `docker compose run --rm --no-deps migrate alembic downgrade 0001`. Текущий API требует 0002. Верните её командой `docker compose run --rm --no-deps migrate` и запустите сервисы. Удаление базовой схемы через Alembic заблокировано.

Для POST /api/v1/events используйте отдельный токен connector и [пример события](../contracts/event.json). Магазин закреплён на сервере. Повтор возвращает duplicate=true, изменение данных при том же идентификаторе даёт 409. Транзакция сохраняет событие и запись очереди вместе. Обработчик помечает запись после подтверждения Kafka в теме shopping.funnel.v1. Сбой между подтверждением и фиксацией может дать повтор. Получатель должен отсекать дубликаты по паре store_id и event_id. При ошибке отправки обработчик повторяет попытку через пять секунд. Тема shopping.errors.v1 зарезервирована, автоматического переноса ошибок пока нет.

## Проверки и выпуск

```sh
uv sync --locked
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked mypy
uv run --locked pytest -q
uv run --locked python checks/contracts_check.py
python checks/stand.py pg cache
docker compose config -q
```

При изменении зависимостей выполните `uv lock`, затем `uv export --locked --no-dev --no-emit-project -o requirements.lock`. Проверьте оба файла. Docker устанавливает пакеты с проверкой хешей. После изменения кода повторите сборку из README.

[GitHub Actions](../.github/workflows/ci.yml) проверяет запросы на слияние и изменения main, включая сквозной тест с фиксированными векторами. Ручной запуск из main дополнительно проверяет Ollama, сканирует оба образа Grype и блокирует выпуск при критических находках. Задание publish загружает проверенные образы в GHCR с меткой SHA коммита. API и обработчик используют один образ. Для выпуска настройте защиту окружения release и права записи пакетов в GitHub. Автоматического развёртывания в облаке нет.

## Диагностика

- `docker compose ps -a` показывает состояние. Для migrate нормален код выхода 0. При ошибке смотрите `docker compose logs --tail 60 migrate api worker`.
- `/live` проверяет процесс. `/ready` проверяет схему и Redis. Redis пока используется для проверки соединения. Готовность поиска и Kafka проверяет `python checks/compose_check.py`.
- При пустой выдаче обновите учебные предложения с нужным кодировщиком. При отказе подключения к базе убедитесь, что секреты соответствуют сохранённому тому.
- `docker compose down` остановит стенд с сохранением данных. Кеш Redis временный. Ключ `-v` удаляет также каталог, события и модели. Используйте его только при намеренном сбросе одноразового стенда.
