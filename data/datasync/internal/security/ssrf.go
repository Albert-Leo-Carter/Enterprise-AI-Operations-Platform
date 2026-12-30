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

// ErrSSRFBlocked is returned whenever an outbound target violates SSRF rules.
var ErrSSRFBlocked = errors.New("outbound request blocked by SSRF policy")

// Resolver abstracts DNS resolution for deterministic testing and DNS rebinding checks.
type Resolver interface {
	LookupIPAddr(ctx context.Context, host string) ([]net.IPAddr, error)
}

// SSRFGuard validates target URLs and pins dialed IP addresses to public ranges only.
type SSRFGuard struct {
	Resolver      Resolver
	AllowLoopback bool
	DialTimeout   time.Duration
}

// NewSSRFGuard creates a strict SSRF guard with default net.DefaultResolver.
func NewSSRFGuard(allowLoopback bool) *SSRFGuard {
	return &SSRFGuard{
		Resolver:      net.DefaultResolver,
		AllowLoopback: allowLoopback,
		DialTimeout:   10 * time.Second,
	}
}

var blockedPrefixes = mustParsePrefixes([]string{
	"0.0.0.0/8",          // RFC 1122 "this" network
	"10.0.0.0/8",         // RFC 1918 private
	"100.64.0.0/10",      // RFC 6598 CGNAT
	"127.0.0.0/8",        // Loopback
	"169.254.0.0/16",     // Link-local / Cloud metadata (AWS/GCP/Azure IMDS)
	"172.16.0.0/12",      // RFC 1918 private
	"192.0.0.0/24",       // IETF protocol assignments
	"192.0.2.0/24",       // TEST-NET-1
	"192.168.0.0/16",     // RFC 1918 private
	"198.18.0.0/15",      // Benchmark
	"198.51.100.0/24",    // TEST-NET-2
	"203.0.113.0/24",     // TEST-NET-3
	"224.0.0.0/4",        // Multicast
	"240.0.0.0/4",        // Reserved
	"255.255.255.255/32", // Broadcast
	"::/128",             // Unspecified IPv6
	"::1/128",            // Loopback IPv6
	"fc00::/7",           // Unique local IPv6
	"fe80::/10",          // Link-local IPv6
	"ff00::/8",           // Multicast IPv6
	"2001:db8::/32",      // Documentation IPv6
})

func mustParsePrefixes(cidrs []string) []netip.Prefix {
	out := make([]netip.Prefix, 0, len(cidrs))
	for _, c := range cidrs {
		out = append(out, netip.MustParsePrefix(c))
	}
	return out
}

// ValidateIP checks a single IP address (unmapping IPv4-in-IPv6 such as ::ffff:127.0.0.1).
func (g *SSRFGuard) ValidateIP(ip net.IP) error {
	addr, ok := netip.AddrFromSlice(ip)
	if !ok {
		return fmt.Errorf("%w: invalid IP address", ErrSSRFBlocked)
	}
	// Unmap ::ffff:127.0.0.1 / ::ffff:169.254.169.254 to its underlying IPv4 address!
	addr = addr.Unmap()

	if g.AllowLoopback && addr.IsLoopback() {
		return nil
	}
	if !addr.IsValid() || addr.IsLoopback() || addr.IsPrivate() ||
		addr.IsLinkLocalUnicast() || addr.IsLinkLocalMulticast() ||
		addr.IsMulticast() || addr.IsUnspecified() {
		return fmt.Errorf("%w: forbidden IP %s", ErrSSRFBlocked, addr.String())
	}
	for _, pfx := range blockedPrefixes {
		if pfx.Contains(addr) {
			return fmt.Errorf("%w: IP %s matches blocked CIDR %s", ErrSSRFBlocked, addr.String(), pfx.String())
		}
	}
	return nil
}

// ValidateURL parses an HTTP/HTTPS URL, resolves its host, and ensures every resolved IP is safe.
func (g *SSRFGuard) ValidateURL(ctx context.Context, rawURL string) (*url.URL, []net.IP, error) {
	u, err := url.Parse(strings.TrimSpace(rawURL))
	if err != nil {
		return nil, nil, fmt.Errorf("%w: malformed URL: %v", ErrSSRFBlocked, err)
	}
	scheme := strings.ToLower(u.Scheme)
	if scheme != "http" && scheme != "https" {
		return nil, nil, fmt.Errorf("%w: scheme %q not permitted", ErrSSRFBlocked, u.Scheme)
	}
	host := u.Hostname()
	if host == "" {
		return nil, nil, fmt.Errorf("%w: empty hostname", ErrSSRFBlocked)
	}
	lowerHost := strings.ToLower(host)
	if !g.AllowLoopback && (lowerHost == "localhost" || strings.HasSuffix(lowerHost, ".localhost") || strings.HasSuffix(lowerHost, ".internal")) {
		return nil, nil, fmt.Errorf("%w: forbidden hostname %q", ErrSSRFBlocked, host)
	}

	ips, err := g.resolveAndValidateHost(ctx, host)
	if err != nil {
		return nil, nil, err
	}
	return u, ips, nil
}

// ValidateHostPort validates a host[:port] target (e.g., SFTP endpoints) against SSRF rules.
func (g *SSRFGuard) ValidateHostPort(ctx context.Context, hostPort string) (string, []net.IP, error) {
	trimmed := strings.TrimSpace(hostPort)
	if trimmed == "" {
		return "", nil, fmt.Errorf("%w: empty host", ErrSSRFBlocked)
	}
	// Strip optional sftp:// prefix if present.
	if strings.Contains(trimmed, "://") {
		u, err := url.Parse(trimmed)
		if err != nil {
			return "", nil, fmt.Errorf("%w: invalid endpoint: %v", ErrSSRFBlocked, err)
		}
		if strings.ToLower(u.Scheme) != "sftp" {
			return "", nil, fmt.Errorf("%w: expected sftp scheme, got %q", ErrSSRFBlocked, u.Scheme)
		}
		trimmed = u.Host
	}
	host := trimmed
	if h, _, err := net.SplitHostPort(trimmed); err == nil {
		host = h
	}
	if host == "" {
		return "", nil, fmt.Errorf("%w: empty hostname", ErrSSRFBlocked)
	}
	ips, err := g.resolveAndValidateHost(ctx, host)
	if err != nil {
		return "", nil, err
	}
	return host, ips, nil
}

func (g *SSRFGuard) resolveAndValidateHost(ctx context.Context, host string) ([]net.IP, error) {
	if ip := net.ParseIP(host); ip != nil {
		if err := g.ValidateIP(ip); err != nil {
			return nil, err
		}
		return []net.IP{ip}, nil
	}

	resolver := g.Resolver
	if resolver == nil {
		resolver = net.DefaultResolver
	}
	addrs, err := resolver.LookupIPAddr(ctx, host)
	if err != nil {
		return nil, fmt.Errorf("%w: DNS resolution failed for %q: %v", ErrSSRFBlocked, host, err)
	}
	if len(addrs) == 0 {
		return nil, fmt.Errorf("%w: DNS returned no IP addresses for %q", ErrSSRFBlocked, host)
	}

	ips := make([]net.IP, 0, len(addrs))
	for _, a := range addrs {
		if err := g.ValidateIP(a.IP); err != nil {
			return nil, err
		}
		ips = append(ips, a.IP)
	}
	return ips, nil
}

// NewSafeHTTPClient returns an *http.Client that:
// 1. Disables automatic HTTP redirects (CheckRedirect -> http.ErrUseLastResponse).
// 2. Disables environment proxy inheritance (Proxy: nil, equivalent to trust_env=False).
// 3. Re-validates DNS and pins the dialed IP inside DialContext (mitigating DNS rebinding).
func (g *SSRFGuard) NewSafeHTTPClient(timeout time.Duration) *http.Client {
	dialTimeout := g.DialTimeout
	if dialTimeout <= 0 {
		dialTimeout = 10 * time.Second
	}
	baseDialer := &net.Dialer{
		Timeout:   dialTimeout,
		KeepAlive: 30 * time.Second,
	}

	transport := &http.Transport{
		Proxy: nil, // Never inherit HTTP_PROXY / HTTPS_PROXY environment variables.
		DialContext: func(ctx context.Context, network, addr string) (net.Conn, error) {
			host, port, err := net.SplitHostPort(addr)
			if err != nil {
				return nil, fmt.Errorf("%w: invalid dial address %q", ErrSSRFBlocked, addr)
			}
			ips, err := g.resolveAndValidateHost(ctx, host)
			if err != nil {
				return nil, err
			}
			var lastErr error
			for _, ip := range ips {
				conn, dialErr := baseDialer.DialContext(ctx, network, net.JoinHostPort(ip.String(), port))
				if dialErr == nil {
					return conn, nil
				}
				lastErr = dialErr
			}
			return nil, lastErr
		},
		MaxIdleConns:          64,
		IdleConnTimeout:       60 * time.Second,
		TLSHandshakeTimeout:   10 * time.Second,
		ExpectContinueTimeout: 1 * time.Second,
	}

	return &http.Client{
		Transport: transport,
		Timeout:   timeout,
		CheckRedirect: func(req *http.Request, via []*http.Request) error {
			return http.ErrUseLastResponse
		},
	}
}
