# EXAMAI backend image (web + worker). Tesseract with English + Hindi is included for scanned papers.
FROM python:3.13-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PIP_NO_CACHE_DIR=1
# Small-server (Render Free, 512 MB) defaults: one web process, one OCR thread, 150-dpi page images. Override in Render > Environment.
ENV WEB_CONCURRENCY=1 OMP_THREAD_LIMIT=1 OCR_DPI=150
RUN apt-get update \
 && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-eng tesseract-ocr-hin libpq5 \
 && rm -rf /var/lib/apt/lists/*
RUN useradd --create-home --uid 10001 app
WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt
COPY . .
RUN sed -i "s/\r$//" docker/entrypoint.sh && chmod +x docker/entrypoint.sh \
 && DJANGO_SETTINGS_MODULE=config.settings.dev python manage.py collectstatic --noinput \
 && chown -R app:app /app
USER app
EXPOSE 8000
ENTRYPOINT ["docker/entrypoint.sh"]
CMD ["web"]
