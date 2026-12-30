# Multi-stage non-root build for EAOP ModelGate High-Concurrency SSE Data-Plane Proxy (Go 1.23)
FROM golang:1.23-alpine AS builder

RUN apk add --no-cache ca-certificates git tzdata

WORKDIR /src/ai/modelgate-proxy

COPY ai/modelgate-proxy/go.mod ./
COPY ai/modelgate-proxy/ ./

RUN go mod tidy && \
    CGO_ENABLED=0 GOOS=linux GOARCH=amd64 go build \
    -trimpath \
    -ldflags="-s -w" \
    -o /out/eaop-modelgate-proxy ./cmd/modelgate-proxy

FROM alpine:3.21 AS runtime

RUN apk add --no-cache ca-certificates tzdata && \
    addgroup -g 10001 -S eaop && \
    adduser -u 10001 -S -G eaop -h /app -s /sbin/nologin eaop

WORKDIR /app

COPY --from=builder --chown=10001:10001 /out/eaop-modelgate-proxy /app/eaop-modelgate-proxy

USER 10001:10001

EXPOSE 8112

ENV MODELGATE_PORT=8112

ENTRYPOINT ["/app/eaop-modelgate-proxy"]
