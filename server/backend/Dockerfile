FROM python:3.15-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_DISABLE_PIP_VERSION_CHECK=1 MALLOC_ARENA_MAX=2
WORKDIR /app
COPY server.txt /app/server.txt
RUN pip install --no-cache-dir -r server.txt && rm -f server.txt
COPY . /app
RUN mkdir -p /app/backup
EXPOSE 28129
CMD ["uvicorn", "server:app", "--host", "0.0.0.0", "--port", "28129", "--proxy-headers", "--forwarded-allow-ips=*"]