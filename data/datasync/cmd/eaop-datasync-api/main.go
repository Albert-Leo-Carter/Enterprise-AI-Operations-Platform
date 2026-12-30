package main

import (
	"context"
	"errors"
	"log/slog"
	"net/http"
	"os"
	"os/signal"
	"syscall"
	"time"

	"github.com/Albert-Leo-Carter/Enterprise-AI-Operations-Platform/data/datasync/internal/api"
	"github.com/Albert-Leo-Carter/Enterprise-AI-Operations-Platform/data/datasync/internal/auth"
	"github.com/Albert-Leo-Carter/Enterprise-AI-Operations-Platform/data/datasync/internal/config"
	"github.com/Albert-Leo-Carter/Enterprise-AI-Operations-Platform/data/datasync/internal/connector"
	"github.com/Albert-Leo-Carter/Enterprise-AI-Operations-Platform/data/datasync/internal/lock"
	"github.com/Albert-Leo-Carter/Enterprise-AI-Operations-Platform/data/datasync/internal/metrics"
	"github.com/Albert-Leo-Carter/Enterprise-AI-Operations-Platform/data/datasync/internal/security"
	"github.com/Albert-Leo-Carter/Enterprise-AI-Operations-Platform/data/datasync/internal/store"
)

func main() {
	logger := slog.New(slog.NewJSONHandler(os.Stdout, &slog.HandlerOptions{Level: slog.LevelInfo}))
	cfg := config.LoadFromEnv()
	if err := cfg.Validate(); err != nil {
		logger.Error("invalid datasync configuration", "error", err)
		os.Exit(1)
	}

	ctx := context.Background()

	var (
		st  store.Store
		err error
	)
	if cfg.DatabaseURL != "" {
		st, err = store.NewPGStore(ctx, cfg.DatabaseURL, cfg.DBMaxConns, cfg.DBMinConns, cfg.DBMaxConnLifetime, cfg.DBHealthCheckPeriod)
		if err != nil {
			logger.Error("failed to initialize PG16 store", "error", security.RedactString(err.Error()))
			os.Exit(1)
		}
		defer st.Close()
	} else if cfg.IsDev() {
		logger.Warn("DATABASE_URL not set in dev mode; starting with in-memory store")
		st = store.NewMemoryStore()
	} else {
		logger.Error("DATABASE_URL is required in non-dev environments")
		os.Exit(1)
	}

	var lk lock.Locker
	if cfg.RedisURL != "" {
		lk, err = lock.NewRedisLocker(cfg.RedisURL, cfg.RedisKeyPrefix, cfg.RedisFailClosed)
		if err != nil {
			logger.Error("failed to initialize Redis 7 locker", "error", security.RedactString(err.Error()))
			os.Exit(1)
		}
		defer func() { _ = lk.Close() }()
	} else if cfg.IsDev() {
		logger.Warn("REDIS_URL not set in dev mode; starting with in-memory locker")
		lk = lock.NewMemoryLocker()
	} else {
		logger.Error("REDIS_URL is required in non-dev environments (Fail-Closed policy)")
		os.Exit(1)
	}

	var cipher *security.CredentialCipher
	if cfg.CredentialKeyBase64 != "" {
		cipher, err = security.NewCredentialCipher(cfg.CredentialKeyBase64, cfg.CredentialLegacyKeys)
		if err != nil {
			logger.Error("invalid DATASYNC_CREDENTIAL_KEY", "error", err)
			os.Exit(1)
		}
	} else if cfg.IsDev() {
		logger.Warn("DATASYNC_CREDENTIAL_KEY not set in dev mode; using ephemeral dev cipher")
		cipher = security.NewDevEphemeralCipher("eaop-datasync-dev-ephemeral")
	} else {
		logger.Error("DATASYNC_CREDENTIAL_KEY is required in non-dev environments")
		os.Exit(1)
	}

	verifier := auth.NewJWKSVerifier(cfg.IAMJWKSURL, cfg.IAMIssuer, cfg.IAMAudience, cfg.JWKSCacheTTL, cfg.JWKSRefreshCooldown)
	ssrfGuard := security.NewSSRFGuard(cfg.IsDev() && cfg.AllowLoopbackInDev)
	registry := connector.NewDefaultRegistry(ssrfGuard)
	reg := metrics.NewRegistry()

	srvHandler := api.NewServer(cfg, st, lk, verifier, registry, cipher, reg, logger)
	httpSrv := &http.Server{
		Addr:              cfg.ListenAddr,
		Handler:           srvHandler,
		ReadHeaderTimeout: 10 * time.Second,
		IdleTimeout:       60 * time.Second,
	}

	go func() {
		logger.Info("starting eaop-datasync-api", "listen_addr", cfg.ListenAddr, "env", cfg.AppEnv)
		if srvErr := httpSrv.ListenAndServe(); srvErr != nil && !errors.Is(srvErr, http.ErrServerClosed) {
			logger.Error("http server fatal error", "error", srvErr)
			os.Exit(1)
		}
	}()

	sigCh := make(chan os.Signal, 1)
	signal.Notify(sigCh, syscall.SIGINT, syscall.SIGTERM)
	<-sigCh

	shutdownCtx, cancel := context.WithTimeout(context.Background(), 15*time.Second)
	defer cancel()
	logger.Info("shutting down eaop-datasync-api")
	if err := httpSrv.Shutdown(shutdownCtx); err != nil {
		logger.Error("graceful shutdown error", "error", err)
	}
}
