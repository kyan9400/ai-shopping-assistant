FROM python:3.12-slim AS deps
COPY requirements.lock /tmp/
RUN pip install --no-cache-dir --require-hashes --only-binary=:all: --prefix=/install -r /tmp/requirements.lock

FROM python:3.12-slim AS runtime
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY --from=deps /install /usr/local
COPY packages packages
COPY apps apps
COPY contracts contracts
RUN mkdir /data && chown 10001:10001 /data
USER 10001:10001
CMD ["uvicorn","apps.api.main:app","--host","0.0.0.0","--port","8000","--no-access-log"]

FROM runtime AS migration
COPY alembic.ini .
COPY db db
COPY database database
CMD ["python","-m","database.bootstrap"]
