FROM python:3.11-slim
WORKDIR /app
COPY . /app
ENV PYTHONPATH=/app/src
CMD ["python3","-m","nhwatch","--db","/tmp/nh.db","serve","--port","24605"]
