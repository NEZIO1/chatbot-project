# syntax=docker/dockerfile:1

# ---- deps stage: install once, cached while package*.json don't change ------
FROM node:26-slim AS deps
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci

# ---- builder stage: the rest of the source, then the production build ------
FROM node:26-slim AS builder
WORKDIR /app
COPY --from=deps /app/node_modules ./node_modules
COPY . .
# BACKEND_URL/BACKEND_API_KEY are read at request time, not at build time
# (frontend/CLAUDE.md, "Deploy") — the build needs neither.
RUN npm run build

# ---- runtime stage: standalone server only, nothing else -------------------
FROM node:26-slim AS runtime
WORKDIR /app

ENV NODE_ENV=production \
    HOSTNAME=0.0.0.0 \
    PORT=8080

# Non-root user. /app stays owned by root and read-only for this user: a
# compromised process cannot rewrite the code it runs (same pattern as
# backend/Dockerfile).
RUN groupadd --system --gid 10001 app \
    && useradd --system --uid 10001 --gid app --no-create-home --shell /usr/sbin/nologin app

# .next/standalone is a pruned copy of node_modules plus server.js — the
# full node_modules from the builder stage never reaches this image.
COPY --from=builder /app/.next/standalone ./
COPY --from=builder /app/.next/static ./.next/static
COPY --from=builder /app/public ./public

USER app

# Cloud Run injects PORT (8080). server.js reads it from the environment
# directly, so no shell expansion is needed here.
CMD ["node", "server.js"]
