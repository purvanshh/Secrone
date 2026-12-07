FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY drone_agent ./drone_agent
COPY app ./app
COPY scripts ./scripts
COPY data ./data
# HF Spaces runs as uid 1000 and expects port 7860; Render/Railway pass $PORT.
RUN mkdir -p /app/data/video/frames && chmod -R a+rwX /app/data
ENV PORT=7860 PYTHONUNBUFFERED=1
EXPOSE 7860
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT}"]
