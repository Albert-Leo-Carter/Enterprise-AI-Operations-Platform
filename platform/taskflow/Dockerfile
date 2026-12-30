# Multi-stage non-root build for EAOP TaskFlow Distributed Scheduler & Execution Engine (Go 1.23)
FROM golang:1.23-alpine AS builder

RUN apk add --no-cache ca-certificates git tzdata

WORKDIR /src/platform/taskflow

COPY platform/taskflow/go.mod ./
COPY platform/taskflow/ ./

RUN go mod tidy && \
    CGO_ENABLED=0 GOOS=linux GOARCH=amd64 go build \
    -trimpath \
    -ldflags="-s -w" \
    -o /out/eaop-taskflow-api ./cmd/taskflow

FROM alpine:3.21 AS runtime

RUN apk add --no-cache ca-certificates tzdata && \
    addgroup -g 10001 -S eaop && \
    adduser -u 10001 -S -G eaop -h /app -s /sbin/nologin eaop

WORKDIR /app

COPY --from=builder --chown=10001:10001 /out/eaop-taskflow-api /app/eaop-taskflow-api
COPY --from=builder --chown=10001:10001 /src/platform/taskflow/migrations /app/migrations

USER 10001:10001

EXPOSE 8110

ENV TASKFLOW_PORT=8110

ENTRYPOINT ["/app/eaop-taskflow-api"]
