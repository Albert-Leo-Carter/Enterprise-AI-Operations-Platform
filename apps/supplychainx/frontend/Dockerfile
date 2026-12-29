# Build stage (context: apps/supplychainx)
FROM node:22-alpine AS builder
WORKDIR /app

COPY frontend/package.json frontend/package-lock.json* ./
RUN if [ -f package-lock.json ]; then npm ci --no-audit --no-fund; else npm install --no-audit --no-fund; fi

COPY frontend/ .
RUN npm run build

# Non-root runtime stage (nginx:1.27-alpine, UID/GID 10001, port 8080)
FROM nginx:1.27-alpine

RUN addgroup -g 10001 -S appuser \
    && adduser -u 10001 -S appuser -G appuser \
    && sed -i 's|^user  nginx;|# user nginx;|' /etc/nginx/nginx.conf \
    && sed -i 's|/var/run/nginx.pid|/tmp/nginx.pid|' /etc/nginx/nginx.conf \
    && mkdir -p /var/cache/nginx /var/log/nginx /etc/nginx/conf.d /usr/share/nginx/html \
    && chown -R appuser:appuser /var/cache/nginx /var/log/nginx /etc/nginx/conf.d /usr/share/nginx/html

COPY --chown=appuser:appuser nginx/security_headers.conf /etc/nginx/security_headers.conf
COPY --chown=appuser:appuser nginx/nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=builder --chown=appuser:appuser /app/dist /usr/share/nginx/html

USER appuser
EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD wget -q -O /dev/null http://127.0.0.1:8080/healthz || exit 1
