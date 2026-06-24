FROM python:3.12-slim
WORKDIR /app
RUN pip install --no-cache-dir prometheus-client==0.21.0
COPY main.py .
EXPOSE 9300
CMD ["python", "main.py"]
