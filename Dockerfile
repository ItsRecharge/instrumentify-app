FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        libheif1 \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY . ./

RUN mkdir -p /app/data /app/logs /app/static/uploads /app/config /app/google_ServiceAccount

EXPOSE 5000

# Single worker. Admin settings persist via mutations on `current_app.config`;
# in gunicorn's prefork model, each worker is a separate Python process with
# its own copy of that dict, so multi-worker deploys would show stale toggles
# 75% of the time after a save (the GET round-robins to a worker that didn't
# see the POST). Traffic for a single school is well within one sync worker.
CMD ["gunicorn", "-w", "1", "-b", "0.0.0.0:5000", "wsgi:app"]
