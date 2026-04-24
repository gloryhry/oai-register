FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_LINK_MODE=copy \
    OPENAI_REGISTER_CHROME_PATH=/usr/bin/chromium \
    OPENAI_REGISTER_CHROMIUM_NO_SANDBOX=1 \
    OPENAI_REGISTER_CHROMIUM_DISABLE_DEV_SHM=1 \
    DISPLAY=:99

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates \
    chromium \
    fonts-liberation \
    fonts-noto-cjk \
    fonts-noto-color-emoji \
    xauth \
    xvfb \
    && rm -rf /var/lib/apt/lists/*

RUN pip install --no-cache-dir uv

COPY pyproject.toml uv.lock README.md ./
COPY src ./src
COPY config.example.toml ./config.example.toml
COPY config.docker.toml ./config.docker.toml
COPY docker-entrypoint.sh /usr/local/bin/docker-entrypoint.sh

RUN chmod +x /usr/local/bin/docker-entrypoint.sh \
    && uv sync --frozen --no-dev

ENTRYPOINT ["docker-entrypoint.sh"]
CMD ["uv", "run", "python", "-m", "openai_register.cli", "register", "--config", "./config.docker.toml", "--headed"]
