FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1 PYTHONUTF8=1 TZ=Asia/Shanghai \
    QUANTAXIS_ENV=prod QA_RUNTIME_DIR=/opt/quantaxis-runtime
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 tzdata \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY local-dev/requirements.lock /tmp/requirements.lock
RUN python -m pip install --no-cache-dir -r /tmp/requirements.lock
COPY . /app
RUN groupadd --gid 1001 quantaxis && useradd --uid 1000 --gid 1001 --create-home quantaxis \
    && mkdir -p /opt/quantaxis-runtime \
    && chown -R quantaxis:quantaxis /opt/quantaxis-runtime
USER quantaxis
EXPOSE 18089
CMD ["python", "-u", "run/start_backend.py", "--env", "prod", "--host", "0.0.0.0", "--port", "18089"]
