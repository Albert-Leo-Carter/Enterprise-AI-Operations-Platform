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

	"github.com/Albert-Leo-Carter/Enterprise-AI-Operations-Platform/ai/modelgate-proxy/internal/api"
	"github.com/Albert-Leo-Carter/Enterprise-AI-Operations-Platform/ai/modelgate-proxy/internal/auth"
	"github.com/Albert-Leo-Carter/Enterprise-AI-Operations-Platform/ai/modelgate-proxy/internal/config"
	"github.com/Albert-Leo-Carter/Enterprise-AI-Operations-Platform/ai/modelgate-proxy/internal/limiter"
	"github.com/Albert-Leo-Carter/Enterprise-AI-Operations-Platform/ai/modelgate-proxy/internal/proxy"
	"github.com/Albert-Leo-Carter/Enterprise-AI-Operations-Platform/ai/modelgate-proxy/internal/security"
)

func main() {
	logger := slog.New(slog.NewJSONHandler(os.Stdout, &slog.HandlerOptions{Level: slog.LevelInfo}))
	slog.SetDefault(logger)

	cfg := config.LoadFromEnv()

	verifier := auth.NewVerifier(cfg.IAMJWKSURL, cfg.IAMIssuer, cfg.IAMAudience, cfg.JWKSRefreshTTL)

	rl, err := limiter.NewRedisLimiter(cfg.RedisURL, cfg.RedisKeyPrefix, cfg.RedisFailClosed, limiter.Limits{
		TenantRPM:         cfg.TenantRPMLimit,
		UserRPM:           cfg.UserRPMLimit,
		TenantConcurrency: cfg.TenantConcurrencyLimit,
		UserConcurrency:   cfg.UserConcurrencyLimit,
		RPMTTLSeconds:     120,
		ConcTTLSeconds:    int(cfg.ConcurrencySlotTTL.Seconds()),
	})
	if err != nil {
		logger.Error("failed to initialize Redis limiter", "error", security.RedactString(err.Error()))
		os.Exit(1)
	}
	defer func() { _ = rl.Close() }()

	ssrfGuard := security.NewSSRFGuard(cfg.AllowedUpstreamHosts...)
	cb := proxy.NewCircuitBreaker(cfg.CBFailureThreshold, cfg.CBResetTimeout, cfg.CBHalfOpenProbes)

	mgProxy, err := proxy.NewModelGateProxy(proxy.ProxyConfig{
		UpstreamURL:                   cfg.UpstreamURL,
		UpstreamHealthPath:            cfg.UpstreamHealthPath,
		MaxBodyBytes:                  cfg.MaxBodyBytes,
		UpstreamResponseHeaderTimeout: cfg.UpstreamResponseHeaderTimeout,
		SSRFGuard:                     ssrfGuard,
		CircuitBreaker:                cb,
		Logger:                        logger,
	})
	if err != nil {
		logger.Error("failed to initialize ModelGate proxy", "error", security.RedactString(err.Error()))
		os.Exit(1)
	}

	router := api.NewRouter(api.RouterDeps{
		Verifier:             verifier,
		Limiter:              rl,
		Proxy:                mgProxy,
		RequireUpstreamReady: cfg.RequireUpstreamReady,
	})

	srv := &http.Server{
		Addr:              ":" + cfg.Port,
		Handler:           router,
		ReadHeaderTimeout: 10 * time.Second,
		IdleTimeout:       120 * time.Second,
		// WriteTimeout is intentionally omitted (0) so long-lived SSE streams are never truncated.
	}

	errCh := make(chan error, 1)
	go func() {
		logger.Info("starting eaop-modelgate-proxy",
			"port", cfg.Port,
			"upstream", security.RedactString(cfg.UpstreamURL),
			"redis_prefix", cfg.RedisKeyPrefix,
			"fail_closed", cfg.RedisFailClosed,
		)
		if serveErr := srv.ListenAndServe(); serveErr != nil && !errors.Is(serveErr, http.ErrServerClosed) {
			errCh <- serveErr
		}
		close(errCh)
	}()

	sigCh := make(chan os.Signal, 1)
	signal.Notify(sigCh, syscall.SIGINT, syscall.SIGTERM)

	select {
	case sig := <-sigCh:
		logger.Info("received shutdown signal", "signal", sig.String())
	case serveErr := <-errCh:
		if serveErr != nil {
			logger.Error("HTTP server exited with error", "error", security.RedactString(serveErr.Error()))
			os.Exit(1)
		}
	}

	shutdownCtx, cancel := context.WithTimeout(context.Background(), 15*time.Second)
	defer cancel()
	if err := srv.Shutdown(shutdownCtx); err != nil {
		logger.Error("graceful shutdown error", "error", security.RedactString(err.Error()))
	}
}
