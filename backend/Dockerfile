FROM python:3.12-slim-bookworm
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates curl \
    && curl -fsSLo /tmp/microsoft-packages.deb https://packages.microsoft.com/config/debian/12/packages-microsoft-prod.deb \
    && dpkg -i /tmp/microsoft-packages.deb \
    && apt-get update && ACCEPT_EULA=Y apt-get install -y --no-install-recommends msodbcsql18 \
    && rm -rf /var/lib/apt/lists/* /tmp/microsoft-packages.deb
COPY backend/requirements.txt /app/backend/requirements.txt
RUN pip install --no-cache-dir -r backend/requirements.txt \
    && useradd --system --user-group --uid 10001 app \
    && install -d -m 0700 -o app -g app /state
COPY backend/*.py /app/backend/
COPY mcp_server/*.py /app/mcp_server/
COPY mcp_server/fixtures /app/mcp_server/fixtures
COPY storage/*.py /app/storage/
COPY storage/migrations /app/storage/migrations
# Release rehearsal: independent oracle, frozen suite, and the Synapse-generated MCP server it reads through.
COPY eval/__init__.py eval/release_oracle.py /app/eval/
COPY eval/release /app/eval/release
COPY agent/__init__.py agent/synapse_auto_server.py agent/synapse_connector.py /app/agent/
USER app
ENV SYNAPSEIQ_DATABASE_URL=sqlite:////state/backend.sqlite3
EXPOSE 8000
CMD ["uvicorn", "mcp_server.app:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
