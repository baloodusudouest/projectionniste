# syntax=docker/dockerfile:1
# ---------- Étape 1 : interface Svelte compilée ----------
FROM node:22-bookworm-slim AS interface
WORKDIR /build
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN mkdir -p /app && npx vite build --outDir /app/static --emptyOutDir

# ---------- Étape 2 : dépendances Python en roues ----------
FROM python:3.12-slim-bookworm AS roues
WORKDIR /build
COPY requirements.txt .
RUN pip wheel --no-cache-dir --wheel-dir /wheels -r requirements.txt

# ---------- Étape 3 : dovi_tool en version figée (binaire statique, somme de contrôle vérifiée) ----------
FROM debian:bookworm-slim AS dovi
# Pour changer de version : la version ET la somme SHA-256 de l'archive (page de la version sur GitHub).
ARG DOVI_TOOL_VERSION=2.3.4
ARG DOVI_TOOL_SHA256=1844258e13c26607b32224bf1fa82b595d3b35949f5467405fda560daad32b3f
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates curl \
    && rm -rf /var/lib/apt/lists/* \
    && curl -fsSL -o /tmp/dovi_tool.tar.gz \
       "https://github.com/quietvoid/dovi_tool/releases/download/${DOVI_TOOL_VERSION}/dovi_tool-${DOVI_TOOL_VERSION}-x86_64-unknown-linux-musl.tar.gz" \
    && echo "${DOVI_TOOL_SHA256}  /tmp/dovi_tool.tar.gz" | sha256sum -c - \
    && tar xzf /tmp/dovi_tool.tar.gz -C /usr/local/bin ./dovi_tool \
    && chmod 755 /usr/local/bin/dovi_tool \
    && /usr/local/bin/dovi_tool --version

# ---------- Étape 4 : image d'exécution ----------
FROM python:3.12-slim-bookworm
LABEL org.opencontainers.image.title="projectionniste" \
      org.opencontainers.image.description="Repère les films Dolby Vision dont la zone utile (L5) fait griser une bande d'image au projecteur" \
      org.opencontainers.image.source="https://github.com/baloodusudouest/projectionniste"

# Versions apt des outils : vides = celles de l'image Debian au moment de la construction, affichées dans les journaux de
# construction et dans Réglages. Pour figer exactement : --build-arg FFMPEG_APT_VERSION=7:5.1.x-… (voir `apt-cache madison ffmpeg`).
ARG FFMPEG_APT_VERSION=""
ARG MKVTOOLNIX_APT_VERSION=""
# gosu : abandon des droits root ; tzdata : heure française ; ffmpeg (ffprobe) et mkvtoolnix : lecture des films
RUN apt-get update && apt-get install -y --no-install-recommends gosu tzdata \
       "ffmpeg${FFMPEG_APT_VERSION:+=$FFMPEG_APT_VERSION}" "mkvtoolnix${MKVTOOLNIX_APT_VERSION:+=$MKVTOOLNIX_APT_VERSION}" \
    && rm -rf /var/lib/apt/lists/* \
    && dpkg-query -W -f='${Package} ${Version}\n' ffmpeg mkvtoolnix

COPY --from=dovi /usr/local/bin/dovi_tool /usr/local/bin/dovi_tool
COPY --from=roues /wheels /wheels
RUN pip install --no-cache-dir /wheels/* && rm -rf /wheels

WORKDIR /app
COPY app ./app
# 0.7.0 : /api/changelog (bas du rail) lit /app/CHANGELOG.md, à côté du dossier app/
COPY CHANGELOG.md ./CHANGELOG.md
COPY --from=interface /app/static ./app/static
COPY entrypoint.sh /entrypoint.sh
RUN chmod 755 /entrypoint.sh

ENV TZ=Europe/Paris \
    PROJECTIONNISTE_DATA=/data \
    PROJECTIONNISTE_PORT=8109 \
    PYTHONUNBUFFERED=1

EXPOSE 8109
HEALTHCHECK --interval=60s --timeout=5s --retries=3 \
  CMD python -c "import os,urllib.request;urllib.request.urlopen('http://127.0.0.1:'+os.environ.get('PROJECTIONNISTE_PORT','8109')+'/health')" || exit 1
ENTRYPOINT ["/entrypoint.sh"]
