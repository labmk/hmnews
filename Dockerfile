# HMNews: one Python stage, no frontend build (server-rendered pages).
FROM docker.io/library/python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1

# The base image is rebuilt on its own schedule; take the distribution's fixes now.
RUN apt-get update && apt-get upgrade -y && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt ./
# Exact versions: a range resolves to whatever PyPI serves on build day.
# pip is a build tool; the app never runs it, so it leaves the image.
RUN pip install --no-cache-dir -r requirements.txt && pip uninstall -y pip

COPY hmnews/ ./hmnews/
# The kit's validator, the one file: `classify` and `kinds` refuse a request exactly as HMC and
# contract-check do (hmnews/routing.py loads it by path). Re-copied by hand with the rest of vendor/hmkit.
COPY vendor/hmkit/tools/hmcontract.py ./vendor/hmkit/tools/hmcontract.py
COPY VERSION LICENSE THIRD-PARTY.md ./
# A broken source fails the build, not the pod.
RUN python -m compileall -q hmnews/

ENV HMNEWS_DATA=/data
VOLUME /data
EXPOSE 8000
CMD ["python", "-m", "uvicorn", "hmnews.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000"]
