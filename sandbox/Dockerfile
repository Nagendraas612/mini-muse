# The image tag and the playwright pip version must match.
FROM mcr.microsoft.com/playwright/python:v1.66.0-noble
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 HOME=/tmp
WORKDIR /opt/worker
COPY requirements.txt .
RUN pip install --no-cache-dir --break-system-packages -r requirements.txt \
    && python3 -c "import sys; assert sys.version_info >= (3, 12)" \
    && mkdir -p /workspace && chown pwuser:pwuser /workspace
COPY worker.py .
USER pwuser
EXPOSE 8001
CMD ["python3", "-m", "uvicorn", "worker:app", "--host", "0.0.0.0", "--port", "8001"]
