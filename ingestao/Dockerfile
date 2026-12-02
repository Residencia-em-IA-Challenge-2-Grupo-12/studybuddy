FROM python:3.12-slim

WORKDIR /app
COPY ingestao/requirements.txt ingestao/requirements.txt
RUN pip install --no-cache-dir -r ingestao/requirements.txt

COPY scripts/sql scripts/sql
COPY ingestao ingestao

ENV PYTHONUNBUFFERED=1 \
    INGESTAO_PDF_DIR=/app/dados/pdfs

CMD ["python", "-m", "ingestao", "rotina"]
