FROM python:3.12.16-alpine3.25

# System dependencies for the verified Alpine runtime; existing Python requirements retained.
RUN apk add --no-cache \
    build-base linux-headers \
    libxml2-dev libxslt-dev libffi-dev openssl-dev \
    tesseract-ocr tesseract-ocr-data-eng ffmpeg curl sqlite-libs

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir --upgrade pip \
    && pip install --no-cache-dir -r requirements.txt \
    && python -m pip check \
    && python -c "import sqlite3; assert sqlite3.sqlite_version_info >= (3,51,3), sqlite3.sqlite_version"

# Normalize source ownership and modes after copying Windows-hosted files.
COPY --chown=0:0 . .
RUN chown -R 0:0 /app \
    && find /app -type d -exec chmod 0755 '{}' + \
    && find /app -type f -exec chmod 0644 '{}' + \
    && adduser -D -u 1000 pandauser \
    && mkdir -p /app/uploads/documents /app/uploads/images /app/uploads/audio /app/user_memories /app/user_pads /app/data \
    && chown -R pandauser:pandauser /app/uploads /app/user_memories /app/user_pads /app/data \
    && chmod -R u=rwX,go= /app/uploads /app/user_memories /app/user_pads /app/data

# Targeted vendor BusyBox security fixes; only the three related packages.
RUN apk add --no-cache --upgrade \
    busybox=1.38.0-r13 busybox-binsh=1.38.0-r13 ssl_client=1.38.0-r13

ENV PANDA_REQUIRE_AUTH=1
USER pandauser
# Build fails before tagging if source or runtime permissions are incorrect.
RUN python -c "import os; assert os.getuid() == 1000; assert not os.access('/app', os.W_OK) and not os.access('/app/app.py', os.W_OK); assert all(os.access('/app/' + p, os.W_OK) for p in ('uploads','user_memories','user_pads','data'))"
EXPOSE 7860
CMD ["gunicorn", "--bind", "0.0.0.0:7860", "--workers", "2", "--threads", "4", "--timeout", "120", "--worker-class", "gthread", "--chdir", "/app", "--access-logfile", "-", "--access-logformat", "%(m)s %(s)s %(L)s", "--error-logfile", "-", "app:app"]
