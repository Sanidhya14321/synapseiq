FROM python:3.12-slim
WORKDIR /app
COPY agent/requirements.txt agent/requirements.txt
COPY integrations/requirements.txt integrations/requirements.txt
COPY ui/requirements.txt ui/requirements.txt
RUN pip install --no-cache-dir -r ui/requirements.txt
COPY agent/*.py agent/
COPY agent/prompts/ agent/prompts/
COPY integrations/*.py integrations/
COPY ui/*.py ui/
COPY ui/.chainlit/config.toml ui/.chainlit/config.toml
COPY ui/chainlit.md ui/chainlit.md
COPY ui/public/ ui/public/
COPY ui/web/ ui/web/
RUN useradd --create-home synapseiq && mkdir -p /app/ui/.state /state && chown -R synapseiq:synapseiq /app/ui /state
USER synapseiq
ENV SYNAPSEIQ_UI_HOST=0.0.0.0 SYNAPSEIQ_UI_PORT=8002
EXPOSE 8002
CMD ["python", "-m", "ui.serve"]
