FROM python:3.11-slim

# Cài ffmpeg (cần cho convert MP3)
RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY server.py .

# Render dùng biến PORT động
ENV PORT=10000

EXPOSE $PORT

# Dùng gunicorn cho production, timeout 300s vì tải video lâu
CMD gunicorn server:app \
    --bind 0.0.0.0:$PORT \
    --workers 2 \
    --timeout 300 \
    --keep-alive 5
