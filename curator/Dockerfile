FROM python:3.12-slim
WORKDIR /app
COPY curator/requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r requirements.txt
COPY curator/*.py curator/
COPY eval/*.py eval/*.json eval/
COPY automation/*.py automation/
COPY automation/packs/ automation/packs/
USER 65532:65532
EXPOSE 8001
CMD ["uvicorn", "curator.app:app", "--host", "0.0.0.0", "--port", "8001", "--no-access-log"]
