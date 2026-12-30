FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt requirements.lock.txt ./
RUN pip install --no-cache-dir -r requirements.lock.txt
COPY . .
RUN useradd -m app && mkdir -p /data && chown app:app /data
USER app
CMD ["python", "-m", "shared.runtime"]
