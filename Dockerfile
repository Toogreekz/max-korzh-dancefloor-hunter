FROM --platform=linux/amd64 python:3.12-slim-bookworm

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    DATA_DIR=/app/data \
    TZ=Europe/Istanbul

RUN apt-get update \
 && apt-get install -y --no-install-recommends xvfb xauth fonts-liberation fonts-noto-color-emoji tzdata ca-certificates \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt \
 && patchright install --with-deps chrome \
 && rm -rf /var/lib/apt/lists/*

COPY app ./app
COPY entrypoint.sh .
RUN chmod +x entrypoint.sh

ENTRYPOINT ["./entrypoint.sh"]
CMD []
