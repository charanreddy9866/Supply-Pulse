FROM python:3.12-slim

WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1

COPY pyproject.toml README.md ./
COPY supplypulse ./supplypulse
COPY simulator ./simulator
RUN pip install --no-cache-dir ".[ai]"

# Default: gateway. docker-compose overrides the command per service.
EXPOSE 8000
CMD ["uvicorn", "supplypulse.apps:gateway_app", "--host", "0.0.0.0", "--port", "8000"]
