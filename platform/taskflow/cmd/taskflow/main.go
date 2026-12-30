package main

import (
	"context"
	"errors"
	"fmt"
	"log/slog"
	"net/http"
	"os"
	"os/signal"
	"syscall"
	"time"

	"github.com/Albert-Leo-Carter/Enterprise-AI-Operations-Platform/platform/taskflow/internal/api"
	"github.com/Albert-Leo-Carter/Enterprise-AI-Operations-Platform/platform/taskflow/internal/auth"
	"github.com/Albert-Leo-Carter/Enterprise-AI-Operations-Platform/platform/taskflow/internal/config"
	"github.com/Albert-Leo-Carter/Enterprise-AI-Operations-Platform/platform/taskflow/internal/coordinator"
	"github.com/Albert-Leo-Carter/Enterprise-AI-Operations-Platform/platform/taskflow/internal/executor"
	"github.com/Albert-Leo-Carter/Enterprise-AI-Operations-Platform/platform/taskflow/internal/security"
	"github.com/Albert-Leo-Carter/Enterprise-AI-Operations-Platform/platform/taskflow/internal/store"
)

func main() {
	cfg := config.Load()

	var logLevel slog.Level
	switch cfg.LogLevel {
	case "debug":
		logLevel = slog.LevelDebug
	case "warn":
		logLevel = slog.LevelWarn
	case "error":
		logLevel = slog.LevelError
	default:
		logLevel = slog.LevelInfo
	}
	logger := slog.New(slog.NewJSONHandler(os.Stdout, &slog.HandlerOptions{Level: logLevel}))

	ctx, cancel := context.WithTimeout(context.Background(), 15*time.Second)
	defer cancel()

	var st store.Store
	if cfg.DatabaseURL != "" {
		pgStore, err := store.NewPGStore(ctx, cfg.DatabaseURL, cfg.DBMaxConns, cfg.DBMinConns)
		if err != nil {
			logger.Error("failed to initialize PG16 store", "error", security.RedactString(err.Error()))
			os.Exit(1)
		}
		st = pgStore
	} else {
		logger.Warn("TASKFLOW_DATABASE_URL is empty; starting with ephemeral in-memory store (dev/test only)")
		st = store.NewMemoryStore()
	}
	defer st.Close()

	coord, err := coordinator.NewRedisCoordinator(cfg.RedisURL, cfg.RedisKeyPrefix, cfg.RedisFailClosed)
	if err != nil {
		logger.Error("failed to initialize Redis coordinator", "error", security.RedactString(err.Error()))
		os.Exit(1)
	}
	defer func() {
		_ = coord.Close()
	}()

	ssrfGuard := security.NewSSRFGuard()
	safeExec := executor.NewSafeExecutor(ssrfGuard, cfg.HTTPMaxResponseBytes)
	pool := executor.NewWorkerPool(
		st,
		coord,
		safeExec,
		logger,
		cfg.WorkerID,
		cfg.WorkerCount,
		cfg.QueueSize,
		cfg.LeaseTTLSeconds,
		cfg.MaxTenantConcurrency,
		cfg.MaxJobConcurrency,
	)
	pool.Start()
	defer pool.Stop()

	verifier := auth.NewVerifier(cfg.IAMJWKSURL, cfg.IAMIssuer, cfg.IAMAudience, cfg.IAMJWKSRefreshTTL)
	handler := &api.Handler{
		Store:       st,
		Coordinator: coord,
		Pool:        pool,
		SSRFGuard:   ssrfGuard,
	}
	router := api.NewRouter(handler, verifier)

	srv := &http.Server{
		Addr:              fmt.Sprintf(":%d", cfg.Port),
		Handler:           router,
		ReadHeaderTimeout: 10 * time.Second,
		ReadTimeout:       30 * time.Second,
		WriteTimeout:      30 * time.Second,
		IdleTimeout:       120 * time.Second,
	}

	errCh := make(chan error, 1)
	go func() {
		logger.Info("starting eaop-taskflow-api", "port", cfg.Port, "workers", cfg.WorkerCount)
		if err := srv.ListenAndServe(); err != nil && !errors.Is(err, http.ErrServerClosed) {
			errCh <- err
		}
	}()

	sigCh := make(chan os.Signal, 1)
	signal.Notify(sigCh, syscall.SIGINT, syscall.SIGTERM)

	select {
	case sig := <-sigCh:
		logger.Info("received shutdown signal", "signal", sig.String())
	case srvErr := <-errCh:
		logger.Error("HTTP server exited unexpectedly", "error", srvErr.Error())
		os.Exit(1)
	}

	shutdownCtx, shutdownCancel := context.WithTimeout(context.Background(), 15*time.Second)
	defer shutdownCancel()
	if err := srv.Shutdown(shutdownCtx); err != nil {
		logger.Error("graceful HTTP shutdown failed", "error", err.Error())
	}
	logger.Info("eaop-taskflow-api stopped cleanly")
}
