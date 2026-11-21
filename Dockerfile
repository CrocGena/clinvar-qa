FROM python:3.12-slim

WORKDIR /app

# System deps needed for psycopg (libpq) and polars
RUN apt-get update && apt-get install -y --no-install-recommends \
    libpq-dev \
    gcc \
    && rm -rf /var/lib/apt/lists/*

# Install Python dependencies first (layer is cached unless pyproject.toml changes)
COPY pyproject.toml .
RUN pip install --no-cache-dir --upgrade pip && \
    pip install --no-cache-dir -e ".[dev]"

# Copy source
COPY src/ src/
COPY config/ config/
COPY sql/ sql/

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

ENTRYPOINT ["python", "-m", "clinvar_qa.cli"]
