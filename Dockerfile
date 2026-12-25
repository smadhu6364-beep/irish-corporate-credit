# Run the whole credit pipeline in one command, no Python setup needed:
#   docker run --rm -v "$PWD/out:/app/outputs" ghcr.io/smadhu6364-beep/irish-corporate-credit
# Downloads the latest SEC filings, then writes memos, CSVs and charts to ./out
FROM python:3.11-slim
LABEL org.opencontainers.image.source="https://github.com/smadhu6364-beep/irish-corporate-credit"
LABEL org.opencontainers.image.description="Corporate credit monitor for 20 Irish-incorporated SEC filers"
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY src ./src
COPY sql ./sql
COPY run.py .
ENV SEC_USER_AGENT="irish-corporate-credit research@example.com"
ENTRYPOINT ["python", "run.py", "--refresh"]
