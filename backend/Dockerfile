FROM python:3.11-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    CAMPAIGN_LIVE_ENABLED=0 \
    CAMPAIGN_LIVE_GATES_ACCEPTED=0

WORKDIR /app

COPY requirements-web.txt requirements-web.lock ./
RUN python -m pip install --no-cache-dir --disable-pip-version-check -r requirements-web.txt

COPY backend ./backend

RUN groupadd --system --gid 10001 campaigncrew \
    && useradd --system --uid 10001 --gid campaigncrew --home-dir /app campaigncrew \
    && mkdir -p /app/artifacts \
    && chown -R campaigncrew:campaigncrew /app

USER campaigncrew
EXPOSE 8001

HEALTHCHECK --interval=30s --timeout=3s --start-period=20s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8001/health', timeout=2)" || exit 1

CMD ["uvicorn", "backend.api:app", "--host", "0.0.0.0", "--port", "8001"]
