package security

import (
	"context"
	"errors"
	"fmt"
	"net"
	"net/http"
	"net/netip"
	"net/url"
	"strings"
	"time"
)

var (
	// ErrSSRFBlocked indicates that an outbound target violated SSRF policy.
	ErrSSRFBlocked = errors.New("outbound target blocked by SSRF policy")
	// ErrRedirectBlocked indicates that an HTTP redirect was blocked.
	ErrRedirectBlocked = errors.New("automatic HTTP redirects are forbidden by SSRF policy")
)

var extraBlockedPrefixes = []netip.Prefix{
	netip.MustParsePrefix("0.0.0.0/8"),       // "This" network
	netip.MustParsePrefix("100.64.0.0/10"),   // CGNAT (RFC 6598)
	netip.MustParsePrefix("169.254.0.0/16"),  // Link-local / cloud metadata
	netip.MustParsePrefix("192.0.0.0/24"),    // IETF protocol assignments
	netip.MustParsePrefix("192.0.2.0/24"),    // TEST-NET-1
	netip.MustParsePrefix("198.18.0.0/15"),   // Benchmark testing
	netip.MustParsePrefix("198.51.100.0/24"), // TEST-NET-2
	netip.MustParsePrefix("203.0.113.0/24"),  // TEST-NET-3
	netip.MustParsePrefix("224.0.0.0/4"),     // Multicast
	netip.MustParsePrefix("240.0.0.0/4"),     // Reserved / broadcast
	netip.MustParsePrefix("100::/64"),        // Discard-only IPv6
	netip.MustParsePrefix("2001:db8::/32"),   // Documentation IPv6
	netip.MustParsePrefix("fc00::/7"),        // Unique local IPv6
	netip.MustParsePrefix("fe80::/10"),       // Link-local IPv6
	netip.MustParsePrefix("ff00::/8"),        // Multicast IPv6
}

// IPResolver abstracts DNS lookups for deterministic testing.
type IPResolver interface {
	LookupIPAddr(ctx context.Context, host string) ([]net.IPAddr, error)
}

// SSRFGuard validates URLs and resolved IP addresses before any network dial.
type SSRFGuard struct {
	Resolver IPResolver
}

// NewSSRFGuard creates an SSRFGuard backed by net.DefaultResolver.
func NewSSRFGuard() *SSRFGuard {
	return &SSRFGuard{Resolver: net.DefaultResolver}
}

// IsBlockedIP returns true if the IP (including IPv4-mapped IPv6) is non-public/unsafe.
func IsBlockedIP(ip net.IP) bool {
	if ip == nil {
		return true
	}
	addr, ok := netip.AddrFromSlice(ip)
	if !ok {
		return true
	}
	// Unmap ::ffff:a.b.c.d to its underlying IPv4 address so IPv4-mapped IPv6 cannot bypass checks.
	addr = addr.Unmap()

	if !addr.IsValid() ||
		addr.IsLoopback() ||
		addr.IsPrivate() ||
		addr.IsLinkLocalUnicast() ||
		addr.IsLinkLocalMulticast() ||
		addr.IsInterfaceLocalMulticast() ||
		addr.IsMulticast() ||
		addr.IsUnspecified() {
		return true
	}
	for _, prefix := range extraBlockedPrefixes {
		if prefix.Contains(addr) {
			return true
		}
	}
	return false
}

// ValidateURL performs static + DNS-resolved SSRF validation on a target URL.
func (g *SSRFGuard) ValidateURL(ctx context.Context, rawURL string) (*url.URL, []net.IP, error) {
	trimmed := strings.TrimSpace(rawURL)
	if trimmed == "" {
		return nil, nil, fmt.Errorf("%w: empty URL", ErrSSRFBlocked)
	}
	parsed, err := url.Parse(trimmed)
	if err != nil {
		return nil, nil, fmt.Errorf("%w: invalid URL syntax: %v", ErrSSRFBlocked, err)
	}
	scheme := strings.ToLower(parsed.Scheme)
	if scheme != "http" && scheme != "https" {
		return nil, nil, fmt.Errorf("%w: unsupported scheme %q", ErrSSRFBlocked, parsed.Scheme)
	}
	if parsed.User != nil {
		return nil, nil, fmt.Errorf("%w: embedded URL credentials are forbidden", ErrSSRFBlocked)
	}
	host := strings.TrimSpace(parsed.Hostname())
	if host == "" {
		return nil, nil, fmt.Errorf("%w: missing host", ErrSSRFBlocked)
	}
	lowerHost := strings.ToLower(host)
	if lowerHost == "localhost" || strings.HasSuffix(lowerHost, ".localhost") || strings.HasSuffix(lowerHost, ".local") || strings.HasSuffix(lowerHost, ".internal") {
		return nil, nil, fmt.Errorf("%w: internal hostname %q is forbidden", ErrSSRFBlocked, host)
	}

	// Literal IP check (covers IPv4, IPv6, IPv4-mapped IPv6).
	if literalIP := net.ParseIP(host); literalIP != nil {
		if IsBlockedIP(literalIP) {
			return nil, nil, fmt.Errorf("%w: IP %s is in a blocked range", ErrSSRFBlocked, literalIP.String())
		}
		return parsed, []net.IP{literalIP}, nil
	}

	resolver := g.Resolver
	if resolver == nil {
		resolver = net.DefaultResolver
	}
	addrs, err := resolver.LookupIPAddr(ctx, host)
	if err != nil {
		return nil, nil, fmt.Errorf("%w: DNS lookup failed for %q: %v", ErrSSRFBlocked, host, err)
	}
	if len(addrs) == 0 {
		return nil, nil, fmt.Errorf("%w: DNS returned no addresses for %q", ErrSSRFBlocked, host)
	}

	validIPs := make([]net.IP, 0, len(addrs))
	for _, a := range addrs {
		if IsBlockedIP(a.IP) {
			return nil, nil, fmt.Errorf("%w: host %q resolved to blocked IP %s", ErrSSRFBlocked, host, a.IP.String())
		}
		validIPs = append(validIPs, a.IP)
	}
	return parsed, validIPs, nil
}

// SafeHTTPClient returns an http.Client with DNS-pinned SSRF dialer, no auto-redirect, and strict timeout.
func (g *SSRFGuard) SafeHTTPClient(timeout time.Duration) *http.Client {
	if timeout <= 0 {
		timeout = 30 * time.Second
	}
	dialer := &net.Dialer{
		Timeout:   minDuration(timeout, 10*time.Second),
		KeepAlive: 30 * time.Second,
	}
	transport := &http.Transport{
		Proxy:                 nil, // Never inherit ambient HTTP_PROXY to bypass SSRF checks
		ForceAttemptHTTP2:     true,
		MaxIdleConns:          32,
		IdleConnTimeout:       30 * time.Second,
		TLSHandshakeTimeout:   minDuration(timeout, 10*time.Second),
		ResponseHeaderTimeout: timeout,
		DialContext: func(ctx context.Context, network, address string) (net.Conn, error) {
			host, port, err := net.SplitHostPort(address)
			if err != nil {
				return nil, fmt.Errorf("%w: invalid dial address %q", ErrSSRFBlocked, address)
			}
			_, ips, err := g.ValidateURL(ctx, "http://"+host)
			if err != nil {
				return nil, err
			}
			var lastErr error
			for _, ip := range ips {
				// Dial the already-validated IP directly to prevent DNS rebinding.
				conn, dialErr := dialer.DialContext(ctx, network, net.JoinHostPort(ip.String(), port))
				if dialErr == nil {
					return conn, nil
				}
				lastErr = dialErr
			}
			if lastErr != nil {
				return nil, lastErr
			}
			return nil, fmt.Errorf("%w: no reachable validated IP for %q", ErrSSRFBlocked, host)
		},
	}

	return &http.Client{
		Transport: transport,
		Timeout:   timeout,
		CheckRedirect: func(req *http.Request, via []*http.Request) error {
			return ErrRedirectBlocked
		},
	}
}

func minDuration(a, b time.Duration) time.Duration {
	if a < b {
		return a
	}
	return b
}
