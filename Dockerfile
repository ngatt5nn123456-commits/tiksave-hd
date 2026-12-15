FROM python:3.11-slim

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -U -r requirements.txt

COPY . .
ENV PORT=8686
EXPOSE 8686

CMD ["python", "server.py"]
