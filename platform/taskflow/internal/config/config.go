package config

import (
	"os"
	"strconv"
	"strings"
	"time"
)

// Config holds runtime configuration for eaop-taskflow-api.
type Config struct {
	Port                 int
	LogLevel             string
	DatabaseURL          string
	DBMaxConns           int32
	DBMinConns           int32
	RedisURL             string
	RedisKeyPrefix       string
	RedisFailClosed      bool
	IAMJWKSURL           string
	IAMIssuer            string
	IAMAudience          string
	IAMJWKSRefreshTTL    time.Duration
	WorkerCount          int
	QueueSize            int
	LeaseTTLSeconds      int
	MaxTenantConcurrency int
	MaxJobConcurrency    int
	SchedulerPollSeconds int
	HTTPMaxResponseBytes int64
	WorkerID             string
}

// Load reads configuration from environment variables with safe EAOP defaults.
func Load() Config {
	hostname, _ := os.Hostname()
	if hostname == "" {
		hostname = "taskflow-worker"
	}
	prefix := getEnv("TASKFLOW_REDIS_KEY_PREFIX", "eaop:taskflow:")
	if !strings.HasSuffix(prefix, ":") {
		prefix += ":"
	}
	return Config{
		Port:                 getEnvInt("TASKFLOW_PORT", 8110),
		LogLevel:             strings.ToLower(getEnv("TASKFLOW_LOG_LEVEL", "info")),
		DatabaseURL:          strings.TrimSpace(getEnv("TASKFLOW_DATABASE_URL", "")),
		DBMaxConns:           int32(getEnvInt("TASKFLOW_DB_MAX_CONNS", 20)),
		DBMinConns:           int32(getEnvInt("TASKFLOW_DB_MIN_CONNS", 2)),
		RedisURL:             strings.TrimSpace(getEnv("TASKFLOW_REDIS_URL", "")),
		RedisKeyPrefix:       prefix,
		RedisFailClosed:      getEnvBool("TASKFLOW_REDIS_FAIL_CLOSED", true),
		IAMJWKSURL:           strings.TrimSpace(getEnv("TASKFLOW_IAM_JWKS_URL", "http://127.0.0.1:8090/.well-known/jwks.json")),
		IAMIssuer:            strings.TrimSpace(getEnv("TASKFLOW_IAM_ISSUER", "https://iam.eaop.internal")),
		IAMAudience:          strings.TrimSpace(getEnv("TASKFLOW_IAM_AUDIENCE", "taskflow")),
		IAMJWKSRefreshTTL:    time.Duration(getEnvInt("TASKFLOW_IAM_JWKS_REFRESH_SECONDS", 300)) * time.Second,
		WorkerCount:          getEnvInt("TASKFLOW_WORKER_COUNT", 8),
		QueueSize:            getEnvInt("TASKFLOW_QUEUE_SIZE", 256),
		LeaseTTLSeconds:      getEnvInt("TASKFLOW_LEASE_TTL_SECONDS", 30),
		MaxTenantConcurrency: getEnvInt("TASKFLOW_MAX_TENANT_CONCURRENCY", 20),
		MaxJobConcurrency:    getEnvInt("TASKFLOW_MAX_JOB_CONCURRENCY", 5),
		SchedulerPollSeconds: getEnvInt("TASKFLOW_SCHEDULER_POLL_SECONDS", 5),
		HTTPMaxResponseBytes: int64(getEnvInt("TASKFLOW_HTTP_MAX_RESPONSE_BYTES", 65536)),
		WorkerID:             getEnv("TASKFLOW_WORKER_ID", hostname),
	}
}

func getEnv(key, fallback string) string {
	if v, ok := os.LookupEnv(key); ok {
		return v
	}
	return fallback
}

func getEnvInt(key string, fallback int) int {
	v, ok := os.LookupEnv(key)
	if !ok || strings.TrimSpace(v) == "" {
		return fallback
	}
	n, err := strconv.Atoi(strings.TrimSpace(v))
	if err != nil {
		return fallback
	}
	return n
}

func getEnvBool(key string, fallback bool) bool {
	v, ok := os.LookupEnv(key)
	if !ok || strings.TrimSpace(v) == "" {
		return fallback
	}
	b, err := strconv.ParseBool(strings.TrimSpace(v))
	if err != nil {
		return fallback
	}
	return b
}
