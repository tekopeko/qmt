# Same shape as mojimakrosi's image: the libraries of requirements.lock
# (production's own versions, 29.11.2026), installed before the code is copied
# so a deploy that only changes code reuses that layer; then the app itself, an
# editable install with no dependencies, so PROJECT_ROOT=/app; start.sh
# migrates then serves on $PORT. Built on the Scaleway box by
# ../webhost/deploy.sh (Docker Compose, ../webhost/compose/).
FROM python:3.12-slim

# the app reports its background failures with print() (the reminders, the
# record of acting as a member, a refused value): unbuffered, each reaches
# the container's log as it happens
ENV PYTHONUNBUFFERED=1
WORKDIR /app
COPY pyproject.toml requirements.lock ./
RUN pip install --no-cache-dir -r requirements.lock
COPY src ./src
COPY alembic.ini serve.py start.sh ./
COPY alembic ./alembic

RUN pip install --no-cache-dir --no-deps -e .

EXPOSE 8000
CMD ["./start.sh"]
