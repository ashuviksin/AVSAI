FROM python:3.12-slim

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .
ENV AVSAI_HOST=0.0.0.0
ENV AVSAI_PORT=8787
EXPOSE 8787

CMD ["python", "app.py"]
