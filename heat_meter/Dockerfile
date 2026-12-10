FROM python:3.12-slim-bookworm
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY app.py camera.py mqtt_output.py ocr.py gemini.py validation.py index.html cloud.html ./
CMD ["python", "app.py"]
