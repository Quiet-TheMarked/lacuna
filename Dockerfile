FROM python:3.12-slim
WORKDIR /app
COPY requirements-beta.txt .
RUN pip install --no-cache-dir -r requirements-beta.txt && useradd --uid 10001 --create-home newsplatform && mkdir /data && chown newsplatform /data
COPY news_live.py beta_service.py editorial_engine.py climate_desk.py inference.py editorial-news.html editorial-sources.json live-news.html live-sources.json critical-assessments.json ./
COPY free_inference.py safe_sources.py intelligence_store.py general_reporting.py intelligence_worker.py personal_api.py intelligence-bundles.json ./
COPY primary_reporting.py reporting_model.py reader_service.py premium_reporting.py editorial_views.py regional_acquisition.py regional-sources.json event_identity.py regional_reporting.py ./
COPY assets ./assets
USER newsplatform
ENV BIND_HOST=0.0.0.0 NEWS_STATE=/data/live-news.json PORT=8080 EDITORIAL_INTERVAL=900 PYTHONUNBUFFERED=1
EXPOSE 8080
CMD ["python", "beta_service.py"]
