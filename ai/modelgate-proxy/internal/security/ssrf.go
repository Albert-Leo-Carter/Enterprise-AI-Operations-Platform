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

	"github.com/Albert-Leo-Carter/Enterprise-AI-Operations-Platform/ai/modelgate-proxy/internal/metrics"
)

var (
	// ErrSSRFBlocked indicates an outbound target violated ModelGate SSRF policy.
	ErrSSRFBlocked = errors.New("upstream target blocked by SSRF policy")
	// ErrRedirectBlocked indicates automatic HTTP redirects are forbidden.
	ErrRedirectBlocked = errors.New("automatic HTTP redirects are forbidden by SSRF policy")
)

var (
	cloudMetadataPrefix = netip.MustParsePrefix("169.254.0.0/16")
	ipv6LinkLocalPrefix = netip.MustParsePrefix("fe80::/10")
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

// IPResolver abstracts DNS resolution for deterministic unit testing.
type IPResolver interface {
	LookupIPAddr(ctx context.Context, host string) ([]net.IPAddr, error)
}

// SSRFGuard validates upstream URLs and resolved IPs before any network dial.
// Explicit AllowedHosts permits trusted internal control-plane services (e.g., eaop-ai-gateway)
// while STILL unconditionally blocking cloud metadata (169.254.0.0/16, fe80::/10),
// non-HTTP(S) schemes, and embedded URL credentials.
type SSRFGuard struct {
	Resolver     IPResolver
	AllowedHosts map[string]struct{}
}

// NewSSRFGuard creates an SSRFGuard with optional explicit internal host allowlist.
func NewSSRFGuard(allowedHosts ...string) *SSRFGuard {
	allowed := make(map[string]struct{}, len(allowedHosts))
	for _, h := range allowedHosts {
		if norm := strings.ToLower(strings.TrimSpace(h)); norm != "" {
			allowed[norm] = struct{}{}
		}
	}
	return &SSRFGuard{
		Resolver:     net.DefaultResolver,
		AllowedHosts: allowed,
	}
}

// IsMetadataIP returns true if the IP is link-local / cloud metadata (always blocked even for allowlisted hosts).
func IsMetadataIP(ip net.IP) bool {
	if ip == nil {
		return true
	}
	addr, ok := netip.AddrFromSlice(ip)
	if !ok {
		return true
	}
	addr = addr.Unmap()
	return !addr.IsValid() || cloudMetadataPrefix.Contains(addr) || ipv6LinkLocalPrefix.Contains(addr) || addr.IsUnspecified()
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

func (g *SSRFGuard) isHostAllowlisted(lowerHost string) bool {
	if len(g.AllowedHosts) == 0 {
		return false
	}
	_, ok := g.AllowedHosts[lowerHost]
	return ok
}

// ValidateURL performs static + DNS-resolved SSRF validation on an upstream URL.
func (g *SSRFGuard) ValidateURL(ctx context.Context, rawURL string) (*url.URL, []net.IP, error) {
	trimmed := strings.TrimSpace(rawURL)
	if trimmed == "" {
		metrics.SSRFBlockedTotal.Inc()
		return nil, nil, fmt.Errorf("%w: empty URL", ErrSSRFBlocked)
	}
	parsed, err := url.Parse(trimmed)
	if err != nil {
		metrics.SSRFBlockedTotal.Inc()
		return nil, nil, fmt.Errorf("%w: invalid URL syntax: %v", ErrSSRFBlocked, err)
	}
	scheme := strings.ToLower(parsed.Scheme)
	if scheme != "http" && scheme != "https" {
		metrics.SSRFBlockedTotal.Inc()
		return nil, nil, fmt.Errorf("%w: unsupported scheme %q", ErrSSRFBlocked, parsed.Scheme)
	}
	if parsed.User != nil {
		metrics.SSRFBlockedTotal.Inc()
		return nil, nil, fmt.Errorf("%w: embedded URL credentials are forbidden", ErrSSRFBlocked)
	}
	host := strings.TrimSpace(parsed.Hostname())
	if host == "" {
		metrics.SSRFBlockedTotal.Inc()
		return nil, nil, fmt.Errorf("%w: missing host", ErrSSRFBlocked)
	}
	lowerHost := strings.ToLower(host)
	allowlisted := g.isHostAllowlisted(lowerHost)

	// Cloud metadata hostnames are unconditionally blocked even if somehow allowlisted.
	if lowerHost == "metadata.google.internal" || lowerHost == "metadata.goog" || lowerHost == "instance-data" {
		metrics.SSRFBlockedTotal.Inc()
		return nil, nil, fmt.Errorf("%w: cloud metadata host %q is forbidden", ErrSSRFBlocked, host)
	}

	if !allowlisted {
		if lowerHost == "localhost" || strings.HasSuffix(lowerHost, ".localhost") || strings.HasSuffix(lowerHost, ".local") || strings.HasSuffix(lowerHost, ".internal") {
			metrics.SSRFBlockedTotal.Inc()
			return nil, nil, fmt.Errorf("%w: internal hostname %q is forbidden", ErrSSRFBlocked, host)
		}
	}

	// Literal IP check (covers IPv4, IPv6, IPv4-mapped IPv6).
	if literalIP := net.ParseIP(host); literalIP != nil {
		if IsMetadataIP(literalIP) {
			metrics.SSRFBlockedTotal.Inc()
			return nil, nil, fmt.Errorf("%w: metadata/unspecified IP %s is forbidden", ErrSSRFBlocked, literalIP.String())
		}
		if !allowlisted && IsBlockedIP(literalIP) {
			metrics.SSRFBlockedTotal.Inc()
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
		metrics.SSRFBlockedTotal.Inc()
		return nil, nil, fmt.Errorf("%w: DNS lookup failed for %q: %v", ErrSSRFBlocked, host, err)
	}
	if len(addrs) == 0 {
		metrics.SSRFBlockedTotal.Inc()
		return nil, nil, fmt.Errorf("%w: DNS returned no addresses for %q", ErrSSRFBlocked, host)
	}

	validIPs := make([]net.IP, 0, len(addrs))
	for _, a := range addrs {
		if IsMetadataIP(a.IP) {
			metrics.SSRFBlockedTotal.Inc()
			return nil, nil, fmt.Errorf("%w: host %q resolved to metadata/unspecified IP %s", ErrSSRFBlocked, host, a.IP.String())
		}
		if !allowlisted && IsBlockedIP(a.IP) {
			metrics.SSRFBlockedTotal.Inc()
			return nil, nil, fmt.Errorf("%w: host %q resolved to blocked IP %s", ErrSSRFBlocked, host, a.IP.String())
		}
		validIPs = append(validIPs, a.IP)
	}
	return parsed, validIPs, nil
}

// SafeTransport returns an *http.Transport with DNS-pinned SSRF dialer, no ambient proxy,
// and configurable ResponseHeaderTimeout (safe for long-lived SSE streams without cutting off body streaming).
func (g *SSRFGuard) SafeTransport(responseHeaderTimeout time.Duration) *http.Transport {
	if responseHeaderTimeout <= 0 {
		responseHeaderTimeout = 60 * time.Second
	}
	dialer := &net.Dialer{
		Timeout:   10 * time.Second,
		KeepAlive: 30 * time.Second,
	}
	return &http.Transport{
		Proxy:                 nil, // Never inherit ambient HTTP_PROXY to bypass SSRF checks
		ForceAttemptHTTP2:     false,
		MaxIdleConns:          128,
		MaxIdleConnsPerHost:   64,
		IdleConnTimeout:       60 * time.Second,
		TLSHandshakeTimeout:   10 * time.Second,
		ResponseHeaderTimeout: responseHeaderTimeout,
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
}

// SafeHTTPClient returns an *http.Client using SafeTransport with automatic redirects disabled.
func (g *SSRFGuard) SafeHTTPClient(timeout time.Duration) *http.Client {
	if timeout <= 0 {
		timeout = 10 * time.Second
	}
	return &http.Client{
		Transport: g.SafeTransport(timeout),
		Timeout:   timeout,
		CheckRedirect: func(req *http.Request, via []*http.Request) error {
			return ErrRedirectBlocked
		},
	}
}
