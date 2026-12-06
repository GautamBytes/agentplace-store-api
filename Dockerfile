FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY store ./store
RUN useradd --create-home store && mkdir /data && chown store:store /data
USER store
ENV STORE_DATABASE=/data/store.sqlite3
EXPOSE 8000
CMD ["python", "-m", "uvicorn", "store.api:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
