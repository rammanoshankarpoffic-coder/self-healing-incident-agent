# Self-healing incident agent - container image.
# The incident bundle is mounted READ-ONLY at /incident; results are written to /app/output.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt

# .dockerignore keeps .env, .git and expected answers out of the image.
COPY . .

RUN useradd --create-home --uid 10001 agent \
 && mkdir -p /app/output \
 && chown -R agent:agent /app/output
USER agent

# Empty values (for example from --env-file) fall back to the defaults after ":-".
ENTRYPOINT ["sh", "-c", "python -m \"${AGENT_ENTRY:-src.agent}\" --incident \"${INCIDENT_PATH:-/incident}\" --out \"${OUTPUT_DIR:-/app/output}\""]
