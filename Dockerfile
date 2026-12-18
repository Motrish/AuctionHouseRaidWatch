FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && groupadd -g 10001 raidwatch && useradd --no-log-init -u 10001 -g 10001 -M raidwatch
COPY auctionhouse ./auctionhouse
USER 10001:10001
EXPOSE 8080
CMD ["sh","-c","python -m auctionhouse.cli init && exec gunicorn --no-control-socket --bind 0.0.0.0:8080 --workers 2 --threads 2 --access-logfile - 'auctionhouse.app:create_app()'"]
