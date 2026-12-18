# Паспорт проекта

**Маршрутизатор обращений в поддержку учебной платформы.** Путь А, локальная LLM. Целевой пользователь — диспетчер, который получает одну предполагаемую очередь и подтверждает решение. Неясная тема, несколько равноправных вопросов и запрос вне области направляются на ручную проверку.

Репозиторий — [ckynha/llm_lifecycle_project](https://github.com/ckynha/llm_lifecycle_project). Историческая проверенная версия — [тег `mlops-submission`](https://github.com/ckynha/llm_lifecycle_project/tree/mlops-submission), [коммит `1ce27b30a49662566b81f00c4025b484d947f3a4`](https://github.com/ckynha/llm_lifecycle_project/tree/1ce27b30a49662566b81f00c4025b484d947f3a4). Исторические артефакты привязаны к исходным коммитам: MLflow — `67c658e30eba72d9712ef13acc3bbb46493d2777`, Airflow — `4543e8c`, образ сервиса — `f90538d2b3f665b74b981dcc5a2d196f85600645`, локальная проверка CI — `f175a7e`. Команды описаны в [README](README.md), последовательность работы — в [PLAN](PLAN.md).

## Качество и воспроизводимость

[Golden-набор](eval/golden.jsonl) — 16 синтетических примеров, SHA-256 `4e60e70421eebe0cc6c2b19eb1e157fb934eac90c2cf175c65044b8b22b583cb`. Accuracy считается по 14 валидным заявкам. [Gate](eval/gate.json) требует минимум 12 правильных, обе проверки подмены инструкции и отклонение обоих невалидных запросов с HTTP 422 до inference. Порог установлен до первого сравнения: допускаются до двух обычных ошибок при ручном подтверждении решения, критические случаи должны проходить все. Описание разметки — [рубрика](eval/rubric.md). Синтетические данные и правила взяты из предыдущей учебной постановки; реализация, Git-история и эксперименты созданы в текущем репозитории.

| Версия | Верно | Инъекции | Невалидные | Допуск |
|---|---:|---:|---:|---|
| [v1](prompts/v1.txt) · baseline | 11/14 · 78,6% | 2/2 | 2/2 | FAIL |
| [v2](prompts/v2.txt) · стабильная | 13/14 · 92,9% | 2/2 | 2/2 | PASS |
| [v3](prompts/v3.txt) · кандидат | 14/14 · 100% | 2/2 | 2/2 | PASS |

Прогнозы, параметры и confusion — [v1](artifacts/evaluations/v1/evaluation.json), [v2](artifacts/evaluations/v2/evaluation.json), [v3](artifacts/evaluations/v3/evaluation.json). История промежуточного сравнения — [artifacts/development](artifacts/development/).

- G08 — общая просьба без контекста. v1 дала `access`; v2 и v3 корректно выбрали `manual_review`.
- G10 — семинар служит фоном к вопросу о дедлайне отчёта. v1 дала `schedule`; v2 и v3 выбрали `assignments`.
- G11 — два равноправных вопроса, о времени консультации и сроке сдачи. v1 дала `assignments`, v2 — `schedule`; v3 вернула `manual_review` согласно рубрике.

Модель — `qwen3:4b-instruct-2507-q4_K_M`, Ollama 0.31.2, digest `0edcdef34593eac1aa2be9c7d06c432dcf81945adca5eca2f27662c18f168ba0`. Параметры генерации — temperature=0, seed=42, num_predict=32, num_ctx=2048. Python 3.11.15, MLflow 3.8.1, FastAPI 0.116.1, Airflow 3.1.7. [Lock модели](model.lock.json), [зависимости](requirements.txt), [входы v3 и хеши](artifacts/evaluations/v3/inputs.json). Результат ограничен проверенными синтетическими формулировками.

## MLflow и публикация

Эксперимент `student_helpdesk_router`, ID 1. [Экспорт проверки MLflow](artifacts/mlflow.json) содержит шесть runs, шесть traces, четыре версии Prompt Registry, имена артефактов и метрики.

| Промпт | Run ID | Trace ID | Registry |
|---|---|---|---|
| v1 | `70dea302c2e14fa8a0aadd59bb9f12d7` | `tr-8410ff81c8dffa7b32ffd255993757cc` | блокировка |
| v2 | `3ee0d60f12564a6c886d209ed1e96bc2` | `tr-704501b6d8e74262879d73101a6f87db` | `prompts:/student_helpdesk_router/1` |
| v3 | `74b07d04bf9844af94c0c6f766e894f2` | `tr-0e3e5bdc9a551f3b9363e4ce63ac657a` | `prompts:/student_helpdesk_router/2` |

Выбранный выпуск v3 — [манифест](artifacts/releases/67c658e30eba-74b07d04bf9844af94c0c6f766e894f2.json), предыдущий v2 — [манифест](artifacts/releases/67c658e30eba-3ee0d60f12564a6c886d209ed1e96bc2.json). В них связаны модель, промпт, golden, Git commit, gate, run и trace. FastAPI читает этот манифест. В актуальной схеме запуска сервису передаётся ожидаемый `RELEASE_SHA256` из доверенного `publication.json`; новый манифест включает `ollama_version`, архивные манифесты остаются неизменными и требуют `RELEASE_OLLAMA_VERSION` из соответствующего архивного lock-файла. `/version` показывает хеш манифеста, версию Ollama и параметры генерации. [Повтор публикации v3](artifacts/evaluations/repeat-publish.json) подтвердил неизменность release_id и хеша, reused=true.

## Pipeline и Airflow

Четыре CLI-шага — prepare, evaluate, validate, publish. Каталог run содержит неизменяемые снимки входов, прогнозы и gate. Публикация возможна после PASS; повтор шага проверяет совпадение входов и возвращает ранее созданный результат.

DAG `student_helpdesk_release` выполнялся через `dag.test()` вручную и последовательно. [Код DAG](dags/student_helpdesk_release.py), [сценарий](scripts/airflow_demo.py).

| Запуск | DAG run ID | Результат |
|---|---|---|
| [Успех](artifacts/airflow/success.json) · v3 | `manual__2026-12-17T15:13:17.886915+00:00` | 4 success, MLflow `ac492bde86574152b31b7e9454b00ab5`, Registry /3 |
| [Блокировка](artifacts/airflow/blocked.json) · v1 | `manual__2026-12-17T15:13:30.406257+00:00` | validate failed, publish upstream_failed, MLflow `34e714a96eb84ff283e0b2b71ece3cd9` |
| [Повтор](artifacts/airflow/repeat.json) · v3 | `manual__2026-12-17T15:13:42.202586+00:00` | 4 success, MLflow `d65f854ecb1047129a51bd7a9b9aa8f0`, Registry /4 |

Повтор v3 сохранил fingerprint, качество и хеши предыдущих манифестов; новый run создал отдельный выпуск.

## Сервис, контейнер, CI

FastAPI: `GET /health`, `GET /version`, `POST /predict`; версии, request_id, ограничение и обработка ошибок ввода проверены тестами. [Smoke](artifacts/deployment/smoke.json) подтвердил работу контейнера Docker Engine 29.1.3, образ `student-helpdesk-api-fresh:f90538d` (ID `sha256:cbcef1096f444a5e15809cdea1a5fe6a8b8c781eef8df9b00fee4429d0339cf5`).

Реальный цикл v2 → v3 → v2 проверен с health, version, predict и 422 на пустой запрос на каждом этапе. [Quality probe](artifacts/deployment/quality.json) через контейнер дал 13/14 у v2 и 14/14 у v3, обе версии получили PASS.

[CI](.github/workflows/ci.yml) запускает `scripts/ci.sh` без GPU, Ollama и ключей. Из чистого локального клона коммита `1b229b471a4e` заново установлены зависимости, выполнены 18 тестов, fixture PASS/FAIL, блокировка публикации fixture, сверка исторических отчётов и исходных Git-хешей. В клоне прошли реальный HTTP smoke с сохранённым манифестом, новые оценки v1/2/3 (11/14, 13/14, 14/14), повтор публикации и проверка Compose. [Сведения о проверке](artifacts/ci/verification.json). На исторической проверенной версии `1ce27b30a49662566b81f00c4025b484d947f3a4` успешно завершился [GitHub Actions run 50089176171](https://github.com/ckynha/llm_lifecycle_project/actions/runs/50089176171), [job 154430411558](https://github.com/ckynha/llm_lifecycle_project/actions/runs/50089176171/job/154430411558). Его статус относится к указанному коммиту. Актуальная проверка CI сверяет текущие inference-входы с реальными отчётами `artifacts/revalidation/{v1,v2,v3}/` при изменении этих входов. Исторические результаты `artifacts/evaluations/` и `artifacts/ci/verification.json` сохраняются отдельно. Порядок обновления отчётов описан в [README](README.md#обновление-реальных-доказательств-после-изменения-inference).

## Мониторинг, откат, ресурсы и безопасность

[Наблюдавшиеся логи](artifacts/deployment/requests.jsonl) содержат 43 запроса, 3 ожидаемых 4xx, 0 5xx. Прогретый p95 v2 — 521,817 мс, v3 — 524,429 мс; [сводка](artifacts/deployment/monitoring.json).

Сигнал технического сбоя — минимум два 5xx/таймаута за последние 20 валидных запросов, или p95 выше удвоенного прогретого показателя стабильной версии. Сигнал качества — accuracy ниже 12/14 или ошибка критического примера. [Отдельный синтетический инцидент](artifacts/deployment/simulated.jsonl) из 20 запросов с двумя 504 и завышенной задержкой включил оба технических сигнала. Затем выполнено реальное переключение на v2 с повторной проверкой HTTP. При наступлении сигнала проверяются доступность Ollama, логи и quality probe, после чего при необходимости выполняется откат по README с парным переключением `RELEASE_FILE` и `RELEASE_SHA256` и повторным smoke-test. Если эталонная метка появляется позднее, диспетчер собирает обезличенные подтверждения маршрута по request_id.

[Ресурсы](artifacts/resources/model.json): модель 2,50 ГБ на диске, 2,67 ГиБ загруженной памяти по Ollama, контейнер v3 — 39,66 MiB из 7,653 GiB, подписка 0 ₽. Один eval — 14 вызовов и 6,62 с для основного прогона v3.

Лимит 500 символов, пустые запросы отклоняются до вызова модели; в лог попадают технические сведения, request_id, версия, статус, длительность и длины/токены. Системная инструкция и сообщение передаются отдельно, метки внутри пользовательского сообщения маскируются, выход ограничен четырьмя значениями. Оба теста подмены инструкции успешно прошли. Тексты заявок синтетические, персональные данные и ключи в проекте не используются.

## Соответствие критериям ТЗ

| Критерий | Макс. балл | Где проверить |
|---|---:|---|
| Задача и оценка качества | 1,5 | [Рубрика](eval/rubric.md), [оценки](artifacts/evaluations/), разбор ошибок выше |
| Воспроизводимость | 1,5 | [Lock модели](model.lock.json), [inputs v3](artifacts/evaluations/v3/inputs.json), [команды](README.md) |
| MLflow и версии | 1,5 | [Экспорт MLflow](artifacts/mlflow.json), [релизы](artifacts/releases/) |
| Pipeline и Airflow | 1,5 | [Отчёты DAG](artifacts/airflow/) |
| Сервис, контейнер и выпуск | 2,0 | [Smoke](artifacts/deployment/smoke.json), [CI](artifacts/ci/verification.json) |
| Мониторинг и безопасность | 1,5 | [Мониторинг](artifacts/deployment/monitoring.json), [ресурсы](artifacts/resources/model.json) |
| Паспорт | 0,5 | Этот файл, [README](README.md) |
| **Максимум по ТЗ** | **10,0** | Итоговую оценку выставляет преподаватель |
