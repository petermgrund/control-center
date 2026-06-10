FROM python:3.11-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app/ ./app/

# config.yaml is NOT copied in — it's mounted read-only at runtime so secrets
# never get baked into the image (see docker-compose.yml).
ENV PYTHONUNBUFFERED=1
EXPOSE 8088

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8088"]
