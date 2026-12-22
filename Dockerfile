FROM python:3.11-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app
COPY pyproject.toml README.md ./
COPY src ./src
COPY data ./data
COPY ui ./ui
RUN pip install --upgrade pip && pip install .
RUN useradd --create-home --uid 10001 appuser && mkdir -p /app/var && chown -R appuser /app
USER appuser
EXPOSE 8000 8501
CMD ["uvicorn", "fintrust.api.main:app", "--host", "0.0.0.0", "--port", "8000"]
