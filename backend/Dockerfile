# One image for the backend API and both workers; docker-compose picks the command.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# poppler: pdfinfo and pdftoppm check and render uploaded trial papers (ingestion/pdf.py).
RUN apt-get update \
    && apt-get install -y --no-install-recommends poppler-utils \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install -r requirements.txt

COPY . .

RUN useradd --create-home --uid 1000 app \
    && mkdir -p /data && chown app:app /data
USER app

EXPOSE 8000
# The API applies pending migrations and loads the demo seed (skipping what
# is already there) before it starts; the workers wait for the API to be
# healthy (docker-compose), so they never see an old schema.
CMD ["sh", "-c", "alembic upgrade head && python -m app.ingestion.load_content --startup && exec uvicorn app.main:app --host 0.0.0.0 --port 8000"]
