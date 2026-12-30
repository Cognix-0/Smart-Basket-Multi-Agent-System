FROM node:24-slim AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web ./
RUN npm run build

FROM python:3.14-slim
WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
COPY --from=web /web/dist web/dist
# SQLite writes grocery.db next to the code, so the plain user needs to own the folder.
RUN useradd app && chown app /app
USER app
EXPOSE 8000
CMD ["sh", "-c", "python seed_data.py --if-empty && exec uvicorn main:app --host 0.0.0.0 --port ${PORT:-8000}"]
