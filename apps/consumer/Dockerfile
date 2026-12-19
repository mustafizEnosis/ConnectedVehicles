FROM python:3.12-slim

WORKDIR /app

RUN apt-get update \
    && apt-get install --no-install-recommends -y openjdk-21-jre \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY stream_consumer.py ./
COPY run_consumer.sh /usr/local/bin/run-consumer

RUN useradd --create-home --uid 10001 appuser
RUN chmod 755 /app/stream_consumer.py /usr/local/bin/run-consumer
USER appuser

CMD ["/usr/local/bin/run-consumer"]