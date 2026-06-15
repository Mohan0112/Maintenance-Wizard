# Universal container — runs on Fly, Cloud Run, Render, Railway, HF Spaces, any VPS/K8s.
FROM python:3.12-slim

WORKDIR /app
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=/app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

EXPOSE 8000
# Honors $PORT if the platform sets one (Cloud Run, Render); defaults to 8000 otherwise.
CMD ["sh", "-c", "uvicorn src.api:app --host 0.0.0.0 --port ${PORT:-8000}"]
