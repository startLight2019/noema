FROM python:3.12-slim

RUN useradd --create-home --shell /bin/sh noema \
    && pip install --no-cache-dir openpyxl>=3.1

USER noema
WORKDIR /workspace
