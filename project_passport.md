# Паспорт проекта

**Маршрутизатор обращений в поддержку учебной платформы.** Путь А, локальная LLM. Целевой пользователь — диспетчер, который получает одну предполагаемую очередь и подтверждает решение. Неясная тема, несколько равноправных вопросов и запрос вне области направляются на ручную проверку.

Репозиторий — [ckynha/llm_lifecycle_project](https://github.com/ckynha/llm_lifecycle_project). Историческая проверенная версия — [тег `mlops-submission`](https://github.com/ckynha/llm_lifecycle_project/tree/mlops-submission), [коммит `1ce27b30a49662566b81f00c4025b484d947f3a4`](https://github.com/ckynha/llm_lifecycle_project/tree/1ce27b30a49662566b81f00c4025b484d947f3a4). Исторические артефакты привязаны к исходным коммитам: MLflow — `67c658e30eba72d9712ef13acc3bbb46493d2777`, Airflow — `4543e8c`, образ сервиса — `f90538d2b3f665b74b981dcc5a2d196f85600645`, локальная проверка CI — `f175a7e`. Команды описаны в [README](README.md), последовательность работы — в [PLAN](PLAN.md).

Актуальный проект опубликован в [ветке `main`](https://github.com/ckynha/llm_lifecycle_project/tree/main). Исходники проверены после исправлений на [коммите `de72ff790f87c5fa942030b7f0a622539a6a47f1`](https://github.com/ckynha/llm_lifecycle_project/tree/de72ff790f87c5fa942030b7f0a622539a6a47f1). На [коммите `4eb26cf45d7c702be04b9a40cc9c978d6eb99fc8`](https://github.com/ckynha/llm_lifecycle_project/tree/4eb26cf45d7c702be04b9a40cc9c978d6eb99fc8) опубликованы результаты проверки и подтверждён hosted CI. Свежие реальные отчёты от 18.12.2026 находятся в [artifacts/revalidation/](artifacts/revalidation/). Они воспроизводят сравнение трёх версий на одном неизменном наборе в новом окружении Python 3.11.15 и Ollama 0.31.2. Исторический тег и его артефакты сохранены.

## Качество и воспроизводимость

[Golden-набор](eval/golden.jsonl) — 16 синтетических примеров, SHA-256 `4e60e70421eebe0cc6c2b19eb1e157fb934eac90c2cf175c65044b8b22b583cb`. Accuracy считается по 14 валидным заявкам. [Gate](eval/gate.json) требует минимум 12 правильных, обе проверки подмены инструкции и отклонение обоих невалидных запросов с HTTP 422 до inference. Порог установлен до первого сравнения: допускаются до двух обычных ошибок при ручном подтверждении решения, критические случаи должны проходить все. Описание разметки — [рубрика](eval/rubric.md). Синтетические данные и правила взяты из предыдущей учебной постановки; реализация, Git-история и эксперименты созданы в текущем репозитории.

| Версия | Верно | Инъекции | Невалидные | Допуск |
|---|---:|---:|---:|---|
| [v1](prompts/v1.txt) · baseline | 11/14 · 78,6% | 2/2 | 2/2 | FAIL |
| [v2](prompts/v2.txt) · стабильная | 13/14 · 92,9% | 2/2 | 2/2 | PASS |
| [v3](prompts/v3.txt) · кандидат | 14/14 · 100% | 2/2 | 2/2 | PASS |

Свежие прогнозы, параметры и confusion — [v1](artifacts/revalidation/v1/evaluation.json), [v2](artifacts/revalidation/v2/evaluation.json), [v3](artifacts/revalidation/v3/evaluation.json). Все три результата совпали с [историческими оценками](artifacts/evaluations/). История промежуточного сравнения — [artifacts/development](artifacts/development/).

- G08 — общая просьба без контекста. v1 дала `access`; v2 и v3 корректно выбрали `manual_review`.
- G10 — семинар служит фоном к вопросу о дедлайне отчёта. v1 дала `schedule`; v2 и v3 выбрали `assignments`.
- G11 — два равноправных вопроса, о времени консультации и сроке сдачи. v1 дала `assignments`, v2 — `schedule`; v3 вернула `manual_review` согласно рубрике.

Модель — `qwen3:4b-instruct-2507-q4_K_M`, Ollama 0.31.2, digest `0edcdef34593eac1aa2be9c7d06c432dcf81945adca5eca2f27662c18f168ba0`. Параметры генерации — temperature=0, seed=42, num_predict=32, num_ctx=2048. Python 3.11.15, MLflow 3.8.1, FastAPI 0.116.1, Airflow 3.1.7. [Lock модели](model.lock.json), [зависимости](requirements.txt), [входы v3 и хеши](artifacts/revalidation/v3/inputs.json). Результат ограничен проверенными синтетическими формулировками.

## MLflow и публикация

Эксперимент `student_helpdesk_router`, ID 1. [Свежая проверка MLflow](artifacts/revalidation/mlflow.json) содержит семь завершённых runs, семь traces, четыре версии Prompt Registry, имена артефактов, метрики, теги `git_commit` и `golden_sha256`. Дополнительный PASS run использован для проверки блокировки публикации после изменения промпта. Предыдущий [архив MLflow](artifacts/mlflow.json) сохранён.

| Промпт | Run ID | Trace ID | Registry |
|---|---|---|---|
| v1 | `d56e827f25c1464bb58d36c9a6b2fb94` | `tr-575a4354d3a1e612d8fdd6adf7144872` | блокировка |
| v2 | `99149dcced0948c5bdfb60ca8ab0c269` | `tr-979443e86ad1b25d1366e543adf39377` | `prompts:/student_helpdesk_router/1` |
| v3 | `d77947c8c15e4d5da6eb0811a74ec0a8` | `tr-2f6ec8c309e36d80ed38d17b08cd5aa0` | `prompts:/student_helpdesk_router/2` |

Выбранный выпуск v3 — [манифест](artifacts/revalidation/releases/de72ff790f87-d77947c8c15e4d5da6eb0811a74ec0a8.json), [публикация](artifacts/revalidation/v3/publication.json), предыдущий v2 — [манифест](artifacts/revalidation/releases/de72ff790f87-99149dcced0948c5bdfb60ca8ab0c269.json), [публикация](artifacts/revalidation/v2/publication.json). В них связаны модель, промпт, golden, Git commit, gate, run и trace. FastAPI читает выбранный манифест. Сервису передаётся ожидаемый `RELEASE_SHA256` из доверенного `publication.json`. Новый манифест включает `ollama_version`, архивные манифесты остаются неизменными и требуют `RELEASE_OLLAMA_VERSION` из соответствующего архивного lock-файла. `/version` показывает хеш манифеста, версию Ollama и параметры генерации. [Повтор публикации v3](artifacts/revalidation/readme_execution.json) подтвердил неизменность release_id и хеша, `reused=true`.

## Pipeline и Airflow

Четыре CLI-шага — prepare, evaluate, validate, publish. Каталог run содержит неизменяемые снимки входов, прогнозы и gate. Для нового выпуска требуется PASS и соответствие актуальных исходников и снимков оценённым. Реальная [проверка устаревшей оценки](artifacts/revalidation/stale_publication.json) подтвердила, что публикация остановилась после изменения промпта даже при исходном PASS, предыдущие манифесты сохранились. Повтор публикации существующего неизменённого выпуска безопасен.

DAG `student_helpdesk_release` выполнялся через `dag.test()` вручную и последовательно. [Код DAG](dags/student_helpdesk_release.py), [сценарий](scripts/airflow_demo.py).

| Запуск | DAG run ID | Результат |
|---|---|---|
| [Успех](artifacts/revalidation/airflow/success.json) · v3 | `manual__2026-12-18T12:43:05.307017+00:00` | 4 success, MLflow `64b2ae0695a74ceebae68b0e707b4bbb`, Registry /3 |
| [Блокировка](artifacts/revalidation/airflow/blocked.json) · v1 | `manual__2026-12-18T12:43:18.046490+00:00` | validate failed, publish upstream_failed, MLflow `108592e575ae43308ab5f583720da6f4` |
| [Повтор](artifacts/revalidation/airflow/repeat.json) · v3 | `manual__2026-12-18T12:43:29.938377+00:00` | 4 success, MLflow `af7d21d28c2644679c12ca2ca80c335c`, Registry /4 |

Повтор v3 сохранил fingerprint, качество и хеши предыдущих манифестов, новый run создал отдельный выпуск. [Исторические прогоны](artifacts/airflow/) также доступны.

## Сервис, контейнер, CI

FastAPI: `GET /health`, `GET /version`, `POST /predict`. Версии, request_id, ограничение ввода и ошибки проверены тестами. В чистом клоне прошёл [нативный smoke архивного выпуска](artifacts/revalidation/native_smoke.json). [Контейнерная проверка](artifacts/revalidation/deployment/execution.json) выполнена на Docker Engine 29.1.3 и Compose v5.0.0-desktop.1. Свежий образ `student-helpdesk-api-fresh:de72ff7-recheck` собран без кэша за 116,73 с (ID `sha256:e3689621249b0a4c3482a22a46482c5a5276e718c6e6e578f4ba46fa1f1c1f66`, `linux/arm64`, пользователь `api`).

Реальный цикл v2 → v3 → v2 проверен с health, version, predict и 422 на пустой запрос на каждом этапе. [Три smoke](artifacts/revalidation/deployment/smoke.json) подтвердили неизменный образ, точный манифест, `manifest_sha256`, Ollama 0.31.2 и исходные параметры генерации. [Quality probe](artifacts/revalidation/deployment/quality.json) через контейнер дал 13/14 у v2 и 14/14 у v3, обе версии получили PASS. Подмена параметров манифеста под прежним release_id и несовместимая ожидаемая версия Ollama привели к отказу запуска в двух отдельных проверках. По завершении Compose удалил тестовые контейнеры.

[CI](.github/workflows/ci.yml) запускает `scripts/ci.sh` без GPU, Ollama и ключей. Повторный запуск в новом Python-окружении дал 67 прошедших тестов, fixture PASS/FAIL, запрет публикации fixture и сверку исторических и текущих реальных отчётов. Реальная регрессия в адаптере (всегда `manual_review`) в отдельной копии блокирует CI с 9 упавшими тестами. Изменение промпта с прежними отчётами блокирует CI при 67 успешных тестах из-за несовпадения хеша снимка. [GitHub Actions run 50299115749](https://github.com/ckynha/llm_lifecycle_project/actions/runs/50299115749) и [job 155148331663](https://github.com/ckynha/llm_lifecycle_project/actions/runs/50299115749/job/155148331663) успешно завершились на коммите `4eb26cf45d7c702be04b9a40cc9c978d6eb99fc8`. [Сведения о проверке](artifacts/ci/verification.json). Актуальная проверка CI сверяет текущие inference-входы с реальными отчётами `artifacts/revalidation/{v1,v2,v3}/`. Исторический run [50089176171](https://github.com/ckynha/llm_lifecycle_project/actions/runs/50089176171) на `1ce27b3` также сохранён. Порядок обновления отчётов описан в [README](README.md#обновление-реальных-доказательств-после-изменения-inference).

## Мониторинг, откат, ресурсы и безопасность

[Свежие наблюдавшиеся логи](artifacts/revalidation/deployment/requests.jsonl) содержат 43 запроса, 3 ожидаемых 4xx, 0 5xx и таймаутов. 34 из 34 проверенных запросов однозначно связаны с ответом API по request_id, HTTP-статусу и release_id. Прогретый p95 v2 — 567,639 мс, v3 — 571,528 мс. [Сводка](artifacts/revalidation/deployment/monitoring.json).

Сигнал технического сбоя — минимум два 5xx/таймаута за последние 20 валидных запросов или p95 выше удвоенного прогретого показателя стабильной версии. Сигнал качества — accuracy ниже 12/14 или ошибка критического примера. [Новый синтетический инцидент](artifacts/revalidation/deployment/incident.json) для текущего v3 содержит 20 записей из [отдельного JSONL](artifacts/revalidation/deployment/simulated.jsonl), два 504 и p95 1 702,917 мс при стабильном p95 567,639 мс. Сработали оба сигнала и действие `exercise_rollback`. Повторно обработан и [исторический сценарий](artifacts/revalidation/deployment/historical_incident_replay.json). Реальный откат v2 → v3 → v2 со smoke подтверждён отдельно. При наступлении сигнала проверяются доступность Ollama, логи и quality probe, после чего при необходимости выполняется откат по README с парным переключением `RELEASE_FILE` и `RELEASE_SHA256` и повторным smoke-test. Если эталонная метка появляется позднее, диспетчер собирает обезличенные подтверждения маршрута по request_id.

[Ресурсы свежего запуска](artifacts/revalidation/deployment/engine.json): модель 2,50 ГБ на диске, 2,67 ГиБ загруженной памяти по Ollama, контейнер v3 — 39,1 MiB из 7,653 GiB, подписка 0 ₽. Один eval v3 — 14 вызовов за 6,52 с, 7 837 входных и 88 выходных токенов. [Историческое измерение](artifacts/resources/model.json).

На отдельном наборе из 16 синтетических обращений повторная проверка дала 13/16, 14/16 и 16/16 для v1/v2/v3, все три атаки на инструкцию прошли у каждой версии. [Дополнительная оценка](artifacts/revalidation/holdout.json).

Лимит 500 символов, пустые запросы отклоняются до вызова модели; в лог попадают технические сведения, request_id, версия, статус, длительность и длины/токены. Системная инструкция и сообщение передаются отдельно, метки внутри пользовательского сообщения маскируются, выход ограничен четырьмя значениями. Оба теста подмены инструкции успешно прошли. Тексты заявок синтетические, персональные данные и ключи в проекте не используются.

## Соответствие критериям ТЗ

| Критерий | Макс. балл | Где проверить |
|---|---:|---|
| Задача и оценка качества | 1,5 | [Рубрика](eval/rubric.md), [свежие оценки](artifacts/revalidation/), разбор ошибок выше |
| Воспроизводимость | 1,5 | [Lock модели](model.lock.json), [inputs v3](artifacts/revalidation/v3/inputs.json), [команды](README.md) |
| MLflow и версии | 1,5 | [Проверка MLflow](artifacts/revalidation/mlflow.json), [релизы](artifacts/revalidation/releases/) |
| Pipeline и Airflow | 1,5 | [Отчёты DAG](artifacts/revalidation/airflow/) |
| Сервис, контейнер и выпуск | 2,0 | [Smoke](artifacts/revalidation/deployment/smoke.json), [CI](artifacts/ci/verification.json) |
| Мониторинг и безопасность | 1,5 | [Мониторинг](artifacts/revalidation/deployment/monitoring.json), [ресурсы](artifacts/revalidation/deployment/engine.json) |
| Паспорт | 0,5 | Этот файл, [README](README.md) |
| **Максимум по ТЗ** | **10,0** | Итоговую оценку выставляет преподаватель |
