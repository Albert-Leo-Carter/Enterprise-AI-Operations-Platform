package auth

import (
	"context"
	"crypto"
	"crypto/rsa"
	"crypto/sha256"
	"encoding/base64"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"math/big"
	"net/http"
	"slices"
	"strings"
	"sync"
	"time"

	"github.com/google/uuid"
)

const (
	// RoleHQSupervisoryView is the EAOP group-wide read-only supervisory role.
	RoleHQSupervisoryView = "GROUP_HQ_SUPERVISORY_VIEW"
)

var (
	ErrUnauthenticated   = errors.New("unauthenticated")
	ErrTenantSpoofing    = errors.New("X-Tenant-Id header does not match JWT tenant_id")
	ErrHQReadOnlyBlocked = errors.New("GROUP_HQ_SUPERVISORY_VIEW is strictly read-only")
)

// Identity represents the verified EAOP IAM principal for a request.
type Identity struct {
	Issuer          string
	UserID          uuid.UUID
	TenantID        uuid.UUID
	TenantCode      string
	TenantType      string
	SessionID       uuid.UUID
	JTI             string
	TokenVersion    int
	Roles           []string
	Audiences       []string
	IsHQSupervisory bool
}

// HasRole reports whether the identity carries the specified role.
func (id Identity) HasRole(role string) bool {
	return slices.Contains(id.Roles, role)
}

// JWKSVerifier performs local RS256 JWT verification using platform/iam JWKS.
type JWKSVerifier struct {
	jwksURL         string
	issuer          string
	audience        string
	cacheTTL        time.Duration
	refreshCooldown time.Duration
	httpClient      *http.Client

	mu          sync.RWMutex
	keys        map[string]*rsa.PublicKey
	expiresAt   time.Time
	lastFetchAt time.Time
	nowFn       func() time.Time
}

// JWK represents an RSA public key entry in /.well-known/jwks.json.
type JWK struct {
	Kty string `json:"kty"`
	Use string `json:"use,omitempty"`
	Alg string `json:"alg,omitempty"`
	Kid string `json:"kid"`
	N   string `json:"n"`
	E   string `json:"e"`
}

// JWKS is the JSON Web Key Set payload returned by platform/iam.
type JWKS struct {
	Keys []JWK `json:"keys"`
}

// NewJWKSVerifier constructs a thread-safe RS256 JWKS verifier.
func NewJWKSVerifier(jwksURL, issuer, audience string, cacheTTL, refreshCooldown time.Duration) *JWKSVerifier {
	if cacheTTL < 10*time.Second {
		cacheTTL = 300 * time.Second
	}
	if refreshCooldown < 0 {
		refreshCooldown = 15 * time.Second
	}
	return &JWKSVerifier{
		jwksURL:         jwksURL,
		issuer:          issuer,
		audience:        audience,
		cacheTTL:        cacheTTL,
		refreshCooldown: refreshCooldown,
		httpClient: &http.Client{
			Timeout: 3 * time.Second,
			CheckRedirect: func(req *http.Request, via []*http.Request) error {
				return http.ErrUseLastResponse
			},
		},
		keys:  make(map[string]*rsa.PublicKey),
		nowFn: time.Now,
	}
}

// LoadJWKS loads a JWKS payload into the local key cache (supports static keys & rotation).
func (v *JWKSVerifier) LoadJWKS(set JWKS) error {
	parsed := make(map[string]*rsa.PublicKey, len(set.Keys))
	for _, k := range set.Keys {
		if k.Kty != "RSA" || strings.TrimSpace(k.Kid) == "" {
			continue
		}
		pub, err := parseRSAPublicKey(k)
		if err != nil {
			return fmt.Errorf("invalid JWK kid=%q: %w", k.Kid, err)
		}
		parsed[k.Kid] = pub
	}
	v.mu.Lock()
	defer v.mu.Unlock()
	now := v.nowFn()
	v.keys = parsed
	v.expiresAt = now.Add(v.cacheTTL)
	v.lastFetchAt = now
	return nil
}

func parseRSAPublicKey(k JWK) (*rsa.PublicKey, error) {
	nBytes, err := base64.RawURLEncoding.DecodeString(k.N)
	if err != nil {
		return nil, fmt.Errorf("decode n: %w", err)
	}
	eBytes, err := base64.RawURLEncoding.DecodeString(k.E)
	if err != nil {
		return nil, fmt.Errorf("decode e: %w", err)
	}
	n := new(big.Int).SetBytes(nBytes)
	e := int(new(big.Int).SetBytes(eBytes).Int64())
	if n.Sign() <= 0 || e <= 0 {
		return nil, errors.New("invalid RSA modulus or exponent")
	}
	return &rsa.PublicKey{N: n, E: e}, nil
}

func (v *JWKSVerifier) getCachedKey(kid string) *rsa.PublicKey {
	v.mu.RLock()
	defer v.mu.RUnlock()
	if v.nowFn().Before(v.expiresAt) {
		if pub, ok := v.keys[kid]; ok {
			return pub
		}
	}
	return nil
}

func (v *JWKSVerifier) fetchJWKS(ctx context.Context) error {
	v.mu.RLock()
	now := v.nowFn()
	canRefresh := len(v.keys) == 0 || !now.Before(v.expiresAt) || v.refreshCooldown == 0 || now.Sub(v.lastFetchAt) >= v.refreshCooldown
	v.mu.RUnlock()
	if !canRefresh || strings.TrimSpace(v.jwksURL) == "" {
		return nil
	}

	req, err := http.NewRequestWithContext(ctx, http.MethodGet, v.jwksURL, nil)
	if err != nil {
		return err
	}
	resp, err := v.httpClient.Do(req)
	if err != nil {
		return fmt.Errorf("fetch JWKS failed: %w", err)
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		return fmt.Errorf("JWKS endpoint returned HTTP %d", resp.StatusCode)
	}
	body, err := io.ReadAll(io.LimitReader(resp.Body, 1<<20))
	if err != nil {
		return fmt.Errorf("read JWKS body: %w", err)
	}
	var set JWKS
	if err := json.Unmarshal(body, &set); err != nil {
		return fmt.Errorf("decode JWKS JSON: %w", err)
	}
	return v.LoadJWKS(set)
}

type jwtHeader struct {
	Alg string `json:"alg"`
	Kid string `json:"kid"`
	Typ string `json:"typ"`
}

type jwtClaims struct {
	Iss   string   `json:"iss"`
	Sub   string   `json:"sub"`
	Aud   any      `json:"aud"`
	Tid   string   `json:"tid"`
	Tcode string   `json:"tcode"`
	Ttype string   `json:"ttype"`
	Sid   string   `json:"sid"`
	Jti   string   `json:"jti"`
	Ver   *int     `json:"ver"`
	Roles []string `json:"roles"`
	Iat   *int64   `json:"iat"`
	Exp   *int64   `json:"exp"`
}

// VerifyToken verifies an RS256 Bearer JWT against cached/fetched JWKS and validates EAOP claims.
func (v *JWKSVerifier) VerifyToken(ctx context.Context, token string) (Identity, error) {
	parts := strings.Split(strings.TrimSpace(token), ".")
	if len(parts) != 3 {
		return Identity{}, fmt.Errorf("%w: malformed JWT structure", ErrUnauthenticated)
	}

	headerBytes, err := base64.RawURLEncoding.DecodeString(parts[0])
	if err != nil {
		return Identity{}, fmt.Errorf("%w: malformed JWT header encoding", ErrUnauthenticated)
	}
	var hdr jwtHeader
	if err := json.Unmarshal(headerBytes, &hdr); err != nil {
		return Identity{}, fmt.Errorf("%w: malformed JWT header JSON", ErrUnauthenticated)
	}
	if hdr.Alg != "RS256" {
		return Identity{}, fmt.Errorf("%w: unsupported JWT alg %q; RS256 required", ErrUnauthenticated, hdr.Alg)
	}
	if strings.TrimSpace(hdr.Kid) == "" {
		return Identity{}, fmt.Errorf("%w: missing JWT kid header", ErrUnauthenticated)
	}

	pub := v.getCachedKey(hdr.Kid)
	if pub == nil {
		if fetchErr := v.fetchJWKS(ctx); fetchErr != nil {
			return Identity{}, fmt.Errorf("%w: %v", ErrUnauthenticated, fetchErr)
		}
		pub = v.getCachedKey(hdr.Kid)
	}
	if pub == nil {
		return Identity{}, fmt.Errorf("%w: signing key kid %q not found in JWKS", ErrUnauthenticated, hdr.Kid)
	}

	sigBytes, err := base64.RawURLEncoding.DecodeString(parts[2])
	if err != nil {
		return Identity{}, fmt.Errorf("%w: malformed JWT signature encoding", ErrUnauthenticated)
	}
	signingInput := parts[0] + "." + parts[1]
	digest := sha256.Sum256([]byte(signingInput))
	if err := rsa.VerifyPKCS1v15(pub, crypto.SHA256, digest[:], sigBytes); err != nil {
		return Identity{}, fmt.Errorf("%w: RS256 signature verification failed", ErrUnauthenticated)
	}

	payloadBytes, err := base64.RawURLEncoding.DecodeString(parts[1])
	if err != nil {
		return Identity{}, fmt.Errorf("%w: malformed JWT payload encoding", ErrUnauthenticated)
	}
	var c jwtClaims
	if err := json.Unmarshal(payloadBytes, &c); err != nil {
		return Identity{}, fmt.Errorf("%w: malformed JWT payload JSON", ErrUnauthenticated)
	}

	// Validate required EAOP IAM claims (aligned with shared/iam_sdk/eaop_iam_sdk/jwks.py).
	if c.Iss != v.issuer {
		return Identity{}, fmt.Errorf("%w: invalid issuer %q", ErrUnauthenticated, c.Iss)
	}
	if c.Exp == nil || c.Iat == nil || c.Ver == nil {
		return Identity{}, fmt.Errorf("%w: missing required temporal/version claims", ErrUnauthenticated)
	}
	nowUnix := v.nowFn().Unix()
	if nowUnix >= *c.Exp {
		return Identity{}, fmt.Errorf("%w: token expired", ErrUnauthenticated)
	}
	if strings.TrimSpace(c.Tcode) == "" || strings.TrimSpace(c.Jti) == "" {
		return Identity{}, fmt.Errorf("%w: missing tcode or jti claim", ErrUnauthenticated)
	}

	audList, err := parseAudiences(c.Aud)
	if err != nil || !slices.Contains(audList, v.audience) {
		return Identity{}, fmt.Errorf("%w: audience %q not permitted", ErrUnauthenticated, v.audience)
	}

	userID, err := uuid.Parse(c.Sub)
	if err != nil {
		return Identity{}, fmt.Errorf("%w: invalid sub UUID", ErrUnauthenticated)
	}
	tenantID, err := uuid.Parse(c.Tid)
	if err != nil {
		return Identity{}, fmt.Errorf("%w: invalid tid UUID", ErrUnauthenticated)
	}
	sessionID, err := uuid.Parse(c.Sid)
	if err != nil {
		return Identity{}, fmt.Errorf("%w: invalid sid UUID", ErrUnauthenticated)
	}

	ttype := c.Ttype
	if ttype == "" {
		ttype = "SUBSIDIARY"
	}

	isHQ := slices.Contains(c.Roles, RoleHQSupervisoryView)
	return Identity{
		Issuer:          c.Iss,
		UserID:          userID,
		TenantID:        tenantID,
		TenantCode:      c.Tcode,
		TenantType:      ttype,
		SessionID:       sessionID,
		JTI:             c.Jti,
		TokenVersion:    *c.Ver,
		Roles:           c.Roles,
		Audiences:       audList,
		IsHQSupervisory: isHQ,
	}, nil
}

func parseAudiences(raw any) ([]string, error) {
	switch v := raw.(type) {
	case string:
		if strings.TrimSpace(v) == "" {
			return nil, errors.New("empty aud")
		}
		return []string{v}, nil
	case []any:
		out := make([]string, 0, len(v))
		for _, item := range v {
			s, ok := item.(string)
			if !ok {
				return nil, errors.New("non-string aud element")
			}
			out = append(out, s)
		}
		if len(out) == 0 {
			return nil, errors.New("empty aud array")
		}
		return out, nil
	default:
		return nil, errors.New("missing aud claim")
	}
}

// ValidateRequestAuth extracts Bearer token, verifies RS256 JWKS, blocks X-Tenant-Id spoofing,
// and blocks all write operations for GROUP_HQ_SUPERVISORY_VIEW.
func (v *JWKSVerifier) ValidateRequestAuth(r *http.Request) (Identity, int, error) {
	authHeader := strings.TrimSpace(r.Header.Get("Authorization"))
	if !strings.HasPrefix(authHeader, "Bearer ") {
		return Identity{}, http.StatusUnauthorized, fmt.Errorf("%w: missing Bearer token", ErrUnauthenticated)
	}
	token := strings.TrimSpace(strings.TrimPrefix(authHeader, "Bearer "))
	if token == "" {
		return Identity{}, http.StatusUnauthorized, fmt.Errorf("%w: empty Bearer token", ErrUnauthenticated)
	}

	id, err := v.VerifyToken(r.Context(), token)
	if err != nil {
		return Identity{}, http.StatusUnauthorized, err
	}

	// Block X-Tenant-Id header spoofing unconditionally.
	if hdrTenant := strings.TrimSpace(r.Header.Get("X-Tenant-Id")); hdrTenant != "" {
		parsedHdr, parseErr := uuid.Parse(hdrTenant)
		if parseErr != nil || parsedHdr != id.TenantID {
			return Identity{}, http.StatusForbidden, ErrTenantSpoofing
		}
	}

	// HQ supervisory view is strictly read-only across all write HTTP methods.
	if id.IsHQSupervisory && isWriteMethod(r.Method) {
		return Identity{}, http.StatusForbidden, ErrHQReadOnlyBlocked
	}

	return id, http.StatusOK, nil
}

func isWriteMethod(method string) bool {
	switch method {
	case http.MethodPost, http.MethodPut, http.MethodPatch, http.MethodDelete:
		return true
	default:
		return false
	}
}

type identityContextKey struct{}

// WithIdentity stores a verified Identity in context.
func WithIdentity(ctx context.Context, id Identity) context.Context {
	return context.WithValue(ctx, identityContextKey{}, id)
}

// FromContext retrieves the verified Identity from context.
func FromContext(ctx context.Context) (Identity, bool) {
	id, ok := ctx.Value(identityContextKey{}).(Identity)
	return id, ok
}
