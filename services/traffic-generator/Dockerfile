FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY generator.py payloads.json ./

# Defaults; override at runtime via env.
ENV API_URL=http://api:8000 \
    RATE_PER_SEC=10 \
    DURATION_SEC=0 \
    LOG_LEVEL=INFO

CMD ["python", "generator.py"]
