FROM python:3.14.11-slim-trixie
RUN pip install --no-cache-dir --root-user-action=ignore confluent-kafka==2.16.2 protobuf==7.37.1 "psycopg[binary]==3.3.10" cryptography==51.0.1
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
ENTRYPOINT ["python", "/ballast/skeleton/standin.py"]
