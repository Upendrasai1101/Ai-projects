FROM python:3.12-slim

# System dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc g++ \
    libxml2-dev libxslt-dev \
    libffi-dev libssl-dev \
    tesseract-ocr tesseract-ocr-eng \
    ffmpeg \
    curl \
    && apt-get clean \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Install Python dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir --upgrade pip \
    && pip install --no-cache-dir -r requirements.txt

# Copy all app files to /app (root)
COPY . .

# Keep application files read-only to the unprivileged runtime user.
RUN useradd -m -u 1000 pandauser \
    && mkdir -p /app/uploads/documents /app/uploads/images /app/uploads/audio /app/user_memories /app/user_pads \
    && chown -R pandauser:pandauser /app/uploads /app/user_memories /app/user_pads \
    && chmod -R u=rwX,go= /app/uploads /app/user_memories /app/user_pads

ENV PANDA_REQUIRE_AUTH=1

USER pandauser

EXPOSE 7860

# CMD points directly to app:app — no path issues
CMD ["gunicorn", \
     "--bind", "0.0.0.0:7860", \
     "--workers", "2", \
     "--threads", "4", \
     "--timeout", "120", \
     "--worker-class", "gthread", \
     "--chdir", "/app", \
     "--access-logfile", "-", \
     "--error-logfile", "-", \
     "app:app"]