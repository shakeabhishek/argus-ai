FROM python:3.11-slim

WORKDIR /app

# Install system dependencies for build and networking
RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    git \
    build-essential \
    antiword \
    tesseract-ocr \
    tesseract-ocr-eng \
    && rm -rf /var/lib/apt/lists/*

# Copy dependencies first for layer caching
COPY requirements.txt .

RUN pip install --no-cache-dir --upgrade pip && \
    pip install --no-cache-dir -r requirements.txt

# Copy application source code and configs
COPY config.py main.py README.md PROJECT_STATE.md ./
COPY src/ ./src/

# Ensure runtime directories exist
RUN mkdir -p /app/data /app/data/qdrant_storage /app/data/academic_docs /app/data/browser_sessions

# Default run command
CMD ["python", "main.py"]
