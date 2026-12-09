# Backend image. For running and testing locally, not for deployment.
# It holds no secrets: every setting is read from the environment at run time.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# Dependencies first, so a code change does not reinstall them.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Owned by root and only readable by the user below: the API cannot rewrite
# its own code.
COPY app/ app/

RUN useradd --uid 10001 --no-create-home --shell /usr/sbin/nologin opoml
USER 10001

EXPOSE 8000

# The slim image has no curl, so the check uses Python.
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --start-interval=2s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/', timeout=3)"]

# 0.0.0.0 is inside the container only; publish the port on 127.0.0.1.
CMD ["python", "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
