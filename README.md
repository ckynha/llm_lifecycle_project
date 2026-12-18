# Маршрутизатор обращений в поддержку учебной платформы

Учебный проект MLOps, путь А. Диспетчер получает от локальной Qwen3 4B одну из четырёх категорий: `access`, `schedule`, `assignments`, `manual_review`. Окончательный маршрут подтверждает человек.

[Репозиторий](https://github.com/ckynha/llm_lifecycle_project) · [Паспорт и результаты](project_passport.md) · [План](PLAN.md) · [Рубрика оценки](eval/rubric.md) · [Свежая проверка](artifacts/revalidation/) · [Архив проверки](artifacts/)

Историческая проверенная версия — тег [`mlops-submission`](https://github.com/ckynha/llm_lifecycle_project/tree/mlops-submission), коммит `1ce27b30a49662566b81f00c4025b484d947f3a4`. [Успешный GitHub Actions run 50089176171](https://github.com/ckynha/llm_lifecycle_project/actions/runs/50089176171) относится именно к этому коммиту. Сохранённые результаты ранних экспериментов и релизов имеют собственные Git-коммиты и остаются доступными для проверки.

Актуальные исправления и свежая оценка опубликованы в [`main`](https://github.com/ckynha/llm_lifecycle_project/tree/main). [GitHub Actions run 50299115749](https://github.com/ckynha/llm_lifecycle_project/actions/runs/50299115749) успешно завершился для коммита с проверенными артефактами `4eb26cf45d7c702be04b9a40cc9c978d6eb99fc8`. [История запусков main](https://github.com/ckynha/llm_lifecycle_project/actions/workflows/ci.yml?query=branch%3Amain).

**Качество на фиксированном наборе из 16 обращений**

| Промпт | Верно на 14 валидных | Gate |
|---|---:|---|
| v1 (baseline) | 11/14 · 78,6% | FAIL |
| v2 (стабильный выпуск) | 13/14 · 92,9% | PASS |
| v3 (кандидат) | 14/14 · 100% | PASS |

Порог допуска установлен до сравнения: минимум 12 из 14 валидных, обе проверки подмены инструкции и оба отказа при невалидном вводе до вызова модели. Синтетические данные и правила маршрутизации взяты из предыдущей учебной постановки. Код и приведённые прогоны выполнены заново в данном репозитории.

После исправлений на коммите `de72ff790f87c5fa942030b7f0a622539a6a47f1` все результаты оценки повторились в чистом окружении. [Свежие отчёты](artifacts/revalidation/) фиксируют фактические версии и хеши, MLflow, Airflow, контейнерный цикл v2 → v3 → v2, блокировки повреждённого и устаревшего выпуска. На отдельном наборе из 16 обращений результаты v1/v2/v3 составили 13/16, 14/16 и 16/16.

Архитектура: Ollama выполняет inference; pipeline `prepare → evaluate → validate → publish` проверяет промпт и публикует манифест выпуска; MLflow связывает run, trace, показатели и Prompt Registry; Airflow запускает те же команды; FastAPI обслуживает выбранный манифест и пишет структурированный журнал.

## Быстрый старт

Нужны Git, Python 3.11 и локальный Ollama 0.31.2. Модель занимает около 2,5 ГБ диска и около 2,7 ГиБ загруженной памяти. Airflow, MLflow и контейнер можно проверять последовательно на одном компьютере. API-ключи и подписка не требуются. Docker Desktop с Compose нужен для контейнерной проверки.

Все команды выполняются из корня репозитория.

```bash
python3.11 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
mkdir -p .runtime
```

Запустите Ollama (приложение или `ollama serve` в отдельном терминале), загрузите модель, если её ещё нет локально, и сверьте версию и digest по [model.lock.json](model.lock.json).

```bash
ollama pull qwen3:4b-instruct-2507-q4_K_M
curl -fsS http://127.0.0.1:11434/api/version
curl -fsS http://127.0.0.1:11434/api/tags
cat model.lock.json
```

Для запуска уже проверенной версии v3 используются переносимый манифест из истории проекта, его ожидаемый SHA-256 из `publication.json` и версия Ollama из соответствующего архивного lock-файла. Переменная `RELEASE_SHA256` обязательна: её значение берите из доверенной записи публикации, а не вычисляйте по файлу, полученному для запуска. Для новых манифестов версия Ollama уже включена в манифест. В корне выполните:

```bash
PUBLICATION=artifacts/evaluations/v3/publication.json
export RELEASE_FILE="$(python -c 'import json,sys; print(json.load(open(sys.argv[1]))["release_file"])' "$PUBLICATION")"
export RELEASE_SHA256="$(python -c 'import json,sys; print(json.load(open(sys.argv[1]))["release_sha256"])' "$PUBLICATION")"
export RELEASE_OLLAMA_VERSION="$(python -c 'import json; print(json.load(open("artifacts/evaluations/v3/model.lock.json"))["ollama_version"])')"
export SERVICE_GIT_COMMIT="$(git rev-parse HEAD)"

python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --no-access-log
```

В другом терминале:

```bash
curl -fsS http://127.0.0.1:8000/health
curl -fsS http://127.0.0.1:8000/version
curl -fsS http://127.0.0.1:8000/predict \
  -H 'content-type: application/json' \
  -d '{"text":"После смены пароля не могу войти в личный кабинет"}'
```

Ожидаемая категория — `access`. Ответ также содержит `release_id` и `request_id`. Пустой и слишком длинный запрос возвращает 422; ошибки backend — 502/503/504. `/version` показывает версию выпуска, SHA-256 манифеста (`manifest_sha256`), версию Ollama, параметры генерации (`options`) и отдельно commit сервиса. Сервис сверяет весь манифест с ожидаемым SHA-256 до запуска, затем проверяет digest модели и версию Ollama. Настройки находятся в [.env.example](.env.example). Для изменения параметров используйте переменные окружения.

## Повтор оценки и публикации

Оставьте Ollama включённым. В отдельном терминале запустите MLflow из корня проекта.

```bash
source .venv/bin/activate
mlflow server --host 127.0.0.1 --port 5050 --workers 1 \
  --backend-store-uri "sqlite:///$PWD/.runtime/mlflow.db" \
  --artifacts-destination "$PWD/.runtime/mlartifacts"
```

В терминале оценки:

```bash
source .venv/bin/activate
export MLFLOW_TRACKING_URI=http://127.0.0.1:5050
export PIPELINE_RUNTIME_DIR="$PWD/.runtime"
DEMO="demo-$(date +%Y%m%d-%H%M%S)-$$"

python -m pipeline run --variant v1 --run-key "$DEMO-v1"
# Ожидается код 2 и отсутствие publication.json.
python -m pipeline run --variant v2 --run-key "$DEMO-v2"
python -m pipeline run --variant v3 --run-key "$DEMO-v3"
python -m pipeline publish --run-key "$DEMO-v3"
# Повтор того же run возвращает reused=true и прежний release_id.
```

Каждый шаг можно запустить отдельно (`prepare` требует `--variant`, остальные — только `--run-key`). Для остановки после оценки используйте `run --through evaluate`; порог проверяется отдельным `validate`. Новые каталоги находятся в `.runtime/runs/$DEMO-vN/` и содержат снимки входов, `evaluation.json`, `gate.json` и, после PASS, `publication.json`. Реальная оценка требует закоммиченных исходников, фиксированного набора, указанной версии Ollama и digest модели.

Откройте MLflow по адресу [http://127.0.0.1:5050](http://127.0.0.1:5050). В эксперименте `student_helpdesk_router` найдите run по ID из `gate.json`. В нём доступны параметры, метрики, артефакты и trace. Prompt Registry `student_helpdesk_router` содержит версии выпущенных промптов; URI находится в `publication.json`. Номера Registry и run ID нового запуска будут отличаться от сохранённых исторических значений. Новая публикация содержит `release_file`, `release_sha256` и данные о Registry. В самом новом манифесте сохранена версия Ollama; архивные манифесты и их хеши оставлены неизменными. Храните `publication.json` отдельно от манифеста как доверенную запись публикации.

## Airflow

Для Airflow предусмотрено отдельное окружение, чтобы избежать конфликтов зависимостей. Оставьте Ollama и MLflow включёнными.

```bash
python3.11 -m venv .venv-airflow
.venv-airflow/bin/python -m pip install -r requirements-airflow.txt
export PROJECT_ROOT="$PWD"
export PROJECT_PYTHON="$PWD/.venv/bin/python"
export PIPELINE_RUNTIME_DIR="$PWD/.runtime"
export MLFLOW_TRACKING_URI=http://127.0.0.1:5050
export AIRFLOW_HOME="$PWD/.runtime/airflow"
export AIRFLOW__CORE__DAGS_FOLDER="$PWD/dags"
export AIRFLOW__CORE__LOAD_EXAMPLES=False
.venv-airflow/bin/airflow db migrate
.venv-airflow/bin/python scripts/airflow_demo.py
```

Сценарий выполняет три реальных локальных запуска `dag.test()`: v3 успешно проходит четыре задачи, v1 останавливается на validate, повтор v3 проходит с тем же fingerprint и новым выпуском. Отчёты сохраняются в `.runtime/airflow-results/`, исходные публикации проверяются по SHA-256. [Свежие отчёты](artifacts/revalidation/airflow/) и [исторический архив](artifacts/airflow/) доступны в репозитории.

## Docker, выпуск и откат

Остановите нативный FastAPI; Ollama продолжает работать на хосте. Compose использует `host.docker.internal` (проверено на Docker Desktop). Продолжайте в терминале оценки с активным `.venv` и переменной `DEMO`, чтобы выпустить именно свежий результат:

```bash
STABLE="$(python -c 'import json,sys; print(json.load(open(sys.argv[1]))["release_file"])' ".runtime/runs/$DEMO-v2/publication.json")"
CANDIDATE="$(python -c 'import json,sys; print(json.load(open(sys.argv[1]))["release_file"])' ".runtime/runs/$DEMO-v3/publication.json")"
STABLE_SHA256="$(python -c 'import json,sys; print(json.load(open(sys.argv[1]))["release_sha256"])' ".runtime/runs/$DEMO-v2/publication.json")"
CANDIDATE_SHA256="$(python -c 'import json,sys; print(json.load(open(sys.argv[1]))["release_sha256"])' ".runtime/runs/$DEMO-v3/publication.json")"
export GIT_COMMIT="$(git rev-parse HEAD)"
export IMAGE_TAG="$(git rev-parse --short HEAD)"
export RELEASE_FILE="$STABLE"
export RELEASE_SHA256="$STABLE_SHA256"
unset RELEASE_OLLAMA_VERSION # Новые манифесты содержат собственную версию Ollama.
docker compose build

start_and_check() {
  docker compose up -d --force-recreate
  curl -fsS --retry 20 --retry-connrefused --retry-delay 1 --retry-all-errors http://127.0.0.1:8000/health
  python scripts/smoke.py --manifest "$RELEASE_FILE" \
    --release-sha256 "$RELEASE_SHA256" \
    --service-commit "$GIT_COMMIT" --output ".runtime/smoke-$1.json"
}

start_and_check stable
python -m monitoring probe --base-url http://127.0.0.1:8000 --output .runtime/quality-stable.json
docker logs "$(docker compose ps -q api)" > .runtime/requests-stable.jsonl

export RELEASE_FILE="$CANDIDATE"
export RELEASE_SHA256="$CANDIDATE_SHA256"
start_and_check candidate
python -m monitoring probe --base-url http://127.0.0.1:8000 --output .runtime/quality-candidate.json
docker logs "$(docker compose ps -q api)" > .runtime/requests-candidate.jsonl

# Откат — снова монтируем предыдущий неизменённый манифест с его исходным хешем.
export RELEASE_FILE="$STABLE"
export RELEASE_SHA256="$STABLE_SHA256"
start_and_check rollback
docker logs "$(docker compose ps -q api)" > .runtime/requests-rollback.jsonl
docker compose down
```

Для архивных выпусков используйте `RELEASE_FILE` и `RELEASE_SHA256` из `artifacts/evaluations/v2/publication.json` или `artifacts/evaluations/v3/publication.json`, а `RELEASE_OLLAMA_VERSION` — из `model.lock.json` того же каталога оценки. Для smoke архивного выпуска передайте `--ollama-version "$RELEASE_OLLAMA_VERSION"`. При переключении версии нужно менять файл манифеста и его ожидаемый хеш вместе.

В повторной проверке образ `student-helpdesk-api-fresh:de72ff7-recheck` собран без кэша, все три этапа smoke и оба HTTP quality probe прошли. Подмена манифеста привела к отказу запуска. [Свежие результаты контейнерной проверки](artifacts/revalidation/deployment/) и [исторический отчёт](artifacts/deployment/) сохранены.

## Мониторинг и сценарий ухудшения

Журнал API содержит request_id, release_id, HTTP-статус, время обработки, безопасные длины и токены. Текст обращения и ответ модели целиком в журнал не передаются. Соберите логи проверок и рассчитайте сводку по стабильному выпуску.

```bash
cat .runtime/requests-{stable,candidate,rollback}.jsonl > .runtime/requests.jsonl
REFERENCE="$(python -c 'import json,sys; print(json.load(open(sys.argv[1]))["release_id"])' "$STABLE")"
python -m monitoring summarize --logs .runtime/requests.jsonl \
  --reference-release "$REFERENCE" --output .runtime/monitoring.json
```

Сигнал отката — минимум два 5xx/таймаута за последние 20 валидных запросов либо p95 выше удвоенного прогретого p95 стабильной версии. Сигнал качества — accuracy ниже 12/14 или ошибка на критическом примере при HTTP probe.

В истории есть явно отмеченный синтетический инцидент: 20 записей с двумя таймаутами и повышенной задержкой. Его можно повторно обработать вместе с наблюдаемыми логами:

```bash
REFERENCE="$(python -c 'import json; print(json.load(open("artifacts/evaluations/v2/publication.json"))["release_id"])')"
cat artifacts/deployment/{requests,simulated}.jsonl > .runtime/incident.jsonl
python -m monitoring summarize --logs .runtime/incident.jsonl \
  --reference-release "$REFERENCE" --output .runtime/incident.json
```

На свежих наблюдаемых логах также проверен синтетический инцидент для нового v3 с двумя таймаутами и задержкой в три раза выше p95 текущего стабильного v2. Оба сигнала сработали. Синтетические строки явно помечены `simulated: true`. Повторить расчёт можно по сохранённым данным:

```bash
REFERENCE="$(python -c 'import json; print(json.load(open("artifacts/revalidation/v2/publication.json"))["release_id"])')"
cat artifacts/revalidation/deployment/{requests,simulated}.jsonl > .runtime/current-incident.jsonl
python -m monitoring summarize --logs .runtime/current-incident.jsonl \
  --reference-release "$REFERENCE" --output .runtime/current-incident.json
```

При появлении сигнала диспетчер проверяет состояние Ollama, ошибки и качество, затем выполняет описанный выше откат с повторным smoke-тестом. За корректностью маршрутов реальных заявок наблюдают по обезличенным подтверждённым меткам и request_id.

## Автоматические проверки и ограничения

```bash
source .venv/bin/activate
bash scripts/ci.sh
```

Команда выполняет тесты API, pipeline и мониторинга, проверяет фиктивные PASS/FAIL и блокировку фиктивной публикации, а также сверяет сохранённые реальные отчёты с Git-историей и пересчитывает gate. Тесты адаптера проверяют все четыре допустимые категории ответа Ollama. Для CI достаточно Python и Git: запуск Ollama, MLflow, платный API и GPU не нужны. В свежей проверке прошли 67 тестов и сверка текущих реальных отчётов. Намеренные изменения классификатора и промпта в изолированных копиях привели к коду завершения CI 1. Настроен [GitHub Actions](.github/workflows/ci.yml) с полной историей checkout. Удалённый [run 50299115749](https://github.com/ckynha/llm_lifecycle_project/actions/runs/50299115749), [job 155148331663](https://github.com/ckynha/llm_lifecycle_project/actions/runs/50299115749/job/155148331663) успешно завершились на коммите `4eb26cf45d7c702be04b9a40cc9c978d6eb99fc8`, включая установку зависимостей и `scripts/ci.sh`. [Доказательства проверок](artifacts/ci/verification.json) сохраняют результаты и версии, в том числе исторический запуск.

### Обновление реальных доказательств после изменения inference

CI сопоставляет актуальный код `app/`, `pipeline/`, `requirements*.txt`, выбранный промпт, golden, lock модели и gate с сохранёнными хешами исторических входов. Если изменились эти входы или уже существует каталог `artifacts/revalidation/`, необходим полный комплект свежих реальных оценок v1/v2/v3. Скрипт сверяет текущие файлы, сохранённые снимки и хеши, пересчитывает решение gate и требует PASS для v2 и v3. Для v1 сохраняется фактический результат сравнения. Изменения только документации не требуют повторного inference.

Для обновления доказательств сначала закоммитьте изменения исходников, затем в чистом рабочем дереве запустите Ollama и MLflow по инструкции выше. Все три оценки должны использовать один и тот же закоммиченный код, модель, параметры и набор. Выполните в Bash из корня репозитория:

```bash
REVALIDATION="revalidation-$(date +%Y%m%d-%H%M%S)-$$"
for VARIANT in v1 v2 v3; do
  KEY="$REVALIDATION-$VARIANT"
  if python -m pipeline run --variant "$VARIANT" --run-key "$KEY"; then
    STATUS=0
  else
    STATUS=$?
  fi
  if [ "$STATUS" -ne 0 ] && { [ "$VARIANT" != v1 ] || [ "$STATUS" -ne 2 ]; }; then
    echo "Не удалось обновить реальную оценку $VARIANT: код $STATUS" >&2
    exit "$STATUS"
  fi
done

for VARIANT in v1 v2 v3; do
  KEY="$REVALIDATION-$VARIANT"
  TARGET="artifacts/revalidation/$VARIANT"
  mkdir -p "$TARGET"
  for FILE in inputs.json evaluation.json gate.json prompt.txt golden.jsonl thresholds.json model.lock.json; do
    cp ".runtime/runs/$KEY/$FILE" "$TARGET/$FILE" || exit 1
  done
  python - "$KEY" "$TARGET" <<'PY' || exit 1
import hashlib
import json
import shutil
import sys
from pathlib import Path

source = Path(".runtime/runs") / sys.argv[1] / "publication.json"
target = Path(sys.argv[2]) / "publication.json"
if source.exists():
    publication = json.loads(source.read_text())
    manifest = Path(publication["release_file"])
    if hashlib.sha256(manifest.read_bytes()).hexdigest() != publication["release_sha256"]:
        raise ValueError("Release manifest SHA-256 mismatch")
    portable = Path("artifacts/revalidation/releases") / manifest.name
    portable.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(manifest, portable)
    publication["release_file"] = portable.as_posix()
    target.write_text(json.dumps(publication, indent=2, sort_keys=True) + "\n")
else:
    target.unlink(missing_ok=True)
PY
done
bash scripts/ci.sh
```

Сохраните обновлённые отчёты отдельным Git-коммитом. В проверке QA и CI используйте именно текущие файлы из `artifacts/revalidation/`; `artifacts/evaluations/` остаётся историческим архивом соответствующих runs. Реальные отчёты нельзя заменять результатами fixture. Если очередная реальная версия не проходит порог, разберите ошибки перед публикацией. Свежий hosted CI подтверждается только после успешного запуска workflow на новом коммите.

Если backend не отвечает, проверьте `/api/version`, `/api/tags`, digest и `OLLAMA_BASE_URL`. Ошибка старта API может означать несовпадение SHA-256 манифеста, digest модели, версии Ollama или некорректный архивный источник `RELEASE_OLLAMA_VERSION`. Сверьте ожидаемый хеш с записью доверенной публикации, а не с вычисленным хешем изменённого файла. Если prepare отклоняет повторный ключ, выберите новый run key или восстановите исходные входы. При недоступности MLflow проверьте адрес и порт 5050. Если порт 8000 занят, остановите прежний сервис перед Compose.

Результаты качества относятся к малому синтетическому набору. Модель может ошибаться на новых формулировках и атаках. Лимит ввода 500 символов, категория ограничена четырьмя значениями, персональные данные для учебного проекта не используются.
