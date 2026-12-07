FROM python:3.12-slim

WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 ANONYMIZED_TELEMETRY=False

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app
COPY demo.py .

# O índice (api/chroma_db) e os dados (api/data) entram por volume no docker-compose.yml, com escrita:
# o `python -m ingestao publicar` troca a coleção ativa sem reiniciar o container.
ENV CHROMA_DIR=/app/chroma_db
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-proxy-headers"]
