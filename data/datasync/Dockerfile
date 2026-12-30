# syntax=docker/dockerfile:1

FROM golang:1.23-alpine AS builder
WORKDIR /src

RUN apk add --no-cache ca-certificates git

COPY . .
RUN go mod tidy && \
    CGO_ENABLED=0 GOOS=linux GOARCH=amd64 go build -trimpath -ldflags="-s -w" -o /out/eaop-datasync-api ./cmd/eaop-datasync-api

FROM alpine:3.21 AS runtime
RUN apk add --no-cache ca-certificates tzdata && \
    addgroup -g 10001 -S appgroup && \
    adduser -u 10001 -S -G appgroup -h /home/appuser -s /sbin/nologin appuser

WORKDIR /app
COPY --from=builder --chown=10001:10001 /out/eaop-datasync-api /usr/local/bin/eaop-datasync-api
COPY --from=builder --chown=10001:10001 /src/migrations /app/migrations

USER 10001:10001
EXPOSE 8111

ENTRYPOINT ["/usr/local/bin/eaop-datasync-api"]
