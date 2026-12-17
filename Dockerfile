FROM python:3.11-slim

ARG GIT_COMMIT=unknown
LABEL org.opencontainers.image.revision=$GIT_COMMIT
ENV SERVICE_GIT_COMMIT=$GIT_COMMIT \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /srv
COPY requirements-api.txt ./
RUN pip install --no-cache-dir -r requirements-api.txt \
    && groupadd --system api \
    && useradd --system --gid api --no-create-home api
COPY app/ ./app/

USER api
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
