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
	"strings"
	"sync"
	"time"

	"github.com/google/uuid"
)

const (
	RoleHQSupervisoryView = "GROUP_HQ_SUPERVISORY_VIEW"
	defaultClockLeeway    = 15 * time.Second
)

var (
	ErrUnauthorized = errors.New("unauthorized")
	ErrForbidden    = errors.New("forbidden")
)

// Identity represents a verified zero-trust EAOP IAM caller.
type Identity struct {
	UserID          uuid.UUID
	TenantID        uuid.UUID
	TenantCode      string
	TenantType      string
	SessionID       uuid.UUID
	JTI             string
	TokenVersion    int
	Roles           []string
	IsHQSupervisory bool
	TraceID         string
}

// JWKSet matches platform/iam /.well-known/jwks.json payload.
type JWKSet struct {
	Keys []JWK `json:"keys"`
}

// JWK represents a single RSA public key entry.
type JWK struct {
	Kty string `json:"kty"`
	Use string `json:"use"`
	Alg string `json:"alg"`
	Kid string `json:"kid"`
	N   string `json:"n"`
	E   string `json:"e"`
}

type jwtHeader struct {
	Alg string `json:"alg"`
	Typ string `json:"typ"`
	Kid string `json:"kid"`
}

type jwtPayload struct {
	Iss    string   `json:"iss"`
	Sub    string   `json:"sub"`
	Aud    any      `json:"aud"`
	TID    string   `json:"tid"`
	TCode  string   `json:"tcode"`
	TType  string   `json:"ttype"`
	SID    string   `json:"sid"`
	JTI    string   `json:"jti"`
	Ver    int      `json:"ver"`
	Roles  []string `json:"roles"`
	PVer   string   `json:"pver"`
	IAT    int64    `json:"iat"`
	EXP    int64    `json:"exp"`
	HQView bool     `json:"is_hq_supervisory_session"`
}

// Verifier validates RS256 IAM JWT tokens locally against cached JWKS public keys.
type Verifier struct {
	jwksURL    string
	issuer     string
	audience   string
	refreshTTL time.Duration
	httpClient *http.Client
	nowFunc    func() time.Time

	refreshMu   sync.Mutex
	mu          sync.RWMutex
	keys        map[string]*rsa.PublicKey
	lastFetched time.Time
	staticOnly  bool
}

// NewVerifier creates a JWKS-backed RS256 verifier.
func NewVerifier(jwksURL, issuer, audience string, refreshTTL time.Duration) *Verifier {
	if refreshTTL <= 0 {
		refreshTTL = 5 * time.Minute
	}
	return &Verifier{
		jwksURL:    strings.TrimSpace(jwksURL),
		issuer:     strings.TrimSpace(issuer),
		audience:   strings.TrimSpace(audience),
		refreshTTL: refreshTTL,
		httpClient: &http.Client{Timeout: 5 * time.Second},
		nowFunc:    time.Now,
		keys:       make(map[string]*rsa.PublicKey),
	}
}

// NewStaticVerifier creates a Verifier pre-populated with static JWKS (ideal for deterministic tests).
func NewStaticVerifier(issuer, audience string, jwks JWKSet) (*Verifier, error) {
	v := NewVerifier("", issuer, audience, time.Hour)
	v.staticOnly = true
	if err := v.loadJWKSet(jwks); err != nil {
		return nil, err
	}
	return v, nil
}

// VerifyToken parses and validates an RS256 JWT token locally and extracts EAOP Identity.
func (v *Verifier) VerifyToken(ctx context.Context, rawToken string) (Identity, error) {
	parts := strings.Split(strings.TrimSpace(rawToken), ".")
	if len(parts) != 3 {
		return Identity{}, fmt.Errorf("%w: malformed JWT structure", ErrUnauthorized)
	}

	headerBytes, err := base64.RawURLEncoding.DecodeString(parts[0])
	if err != nil {
		return Identity{}, fmt.Errorf("%w: invalid JWT header encoding", ErrUnauthorized)
	}
	var hdr jwtHeader
	if err := json.Unmarshal(headerBytes, &hdr); err != nil {
		return Identity{}, fmt.Errorf("%w: invalid JWT header JSON", ErrUnauthorized)
	}
	if hdr.Alg != "RS256" {
		return Identity{}, fmt.Errorf("%w: unsupported JWT algorithm %q (only RS256 allowed)", ErrUnauthorized, hdr.Alg)
	}
	if strings.TrimSpace(hdr.Kid) == "" {
		return Identity{}, fmt.Errorf("%w: missing kid in JWT header", ErrUnauthorized)
	}

	pubKey, err := v.getPublicKey(ctx, hdr.Kid)
	if err != nil {
		return Identity{}, fmt.Errorf("%w: %v", ErrUnauthorized, err)
	}

	sigBytes, err := base64.RawURLEncoding.DecodeString(parts[2])
	if err != nil {
		return Identity{}, fmt.Errorf("%w: invalid JWT signature encoding", ErrUnauthorized)
	}
	signingInput := parts[0] + "." + parts[1]
	digest := sha256.Sum256([]byte(signingInput))
	if err := rsa.VerifyPKCS1v15(pubKey, crypto.SHA256, digest[:], sigBytes); err != nil {
		return Identity{}, fmt.Errorf("%w: RS256 signature verification failed", ErrUnauthorized)
	}

	payloadBytes, err := base64.RawURLEncoding.DecodeString(parts[1])
	if err != nil {
		return Identity{}, fmt.Errorf("%w: invalid JWT payload encoding", ErrUnauthorized)
	}
	var claims jwtPayload
	if err := json.Unmarshal(payloadBytes, &claims); err != nil {
		return Identity{}, fmt.Errorf("%w: invalid JWT payload JSON", ErrUnauthorized)
	}

	now := v.nowFunc()
	if v.issuer != "" && claims.Iss != v.issuer {
		return Identity{}, fmt.Errorf("%w: issuer mismatch", ErrUnauthorized)
	}
	if v.audience != "" && !audienceMatches(claims.Aud, v.audience) {
		return Identity{}, fmt.Errorf("%w: audience mismatch", ErrUnauthorized)
	}
	if claims.EXP == 0 || now.After(time.Unix(claims.EXP, 0).Add(defaultClockLeeway)) {
		return Identity{}, fmt.Errorf("%w: token expired", ErrUnauthorized)
	}
	if claims.IAT > 0 && now.Add(defaultClockLeeway).Before(time.Unix(claims.IAT, 0)) {
		return Identity{}, fmt.Errorf("%w: token used before issued-at", ErrUnauthorized)
	}

	userID, err := uuid.Parse(claims.Sub)
	if err != nil {
		return Identity{}, fmt.Errorf("%w: invalid sub UUID", ErrUnauthorized)
	}
	tenantID, err := uuid.Parse(claims.TID)
	if err != nil {
		return Identity{}, fmt.Errorf("%w: invalid tid UUID", ErrUnauthorized)
	}
	sessionID := uuid.Nil
	if claims.SID != "" {
		if sid, parseErr := uuid.Parse(claims.SID); parseErr == nil {
			sessionID = sid
		}
	}
	if strings.TrimSpace(claims.JTI) == "" {
		return Identity{}, fmt.Errorf("%w: missing jti claim", ErrUnauthorized)
	}

	tenantType := claims.TType
	if tenantType == "" {
		tenantType = "SUBSIDIARY"
	}
	isHQ := claims.HQView
	for _, r := range claims.Roles {
		if r == RoleHQSupervisoryView {
			isHQ = true
			break
		}
	}

	return Identity{
		UserID:          userID,
		TenantID:        tenantID,
		TenantCode:      claims.TCode,
		TenantType:      tenantType,
		SessionID:       sessionID,
		JTI:             claims.JTI,
		TokenVersion:    claims.Ver,
		Roles:           claims.Roles,
		IsHQSupervisory: isHQ,
	}, nil
}

func (v *Verifier) getPublicKey(ctx context.Context, kid string) (*rsa.PublicKey, error) {
	v.mu.RLock()
	key, exists := v.keys[kid]
	fresh := v.staticOnly || (!v.lastFetched.IsZero() && v.nowFunc().Sub(v.lastFetched) < v.refreshTTL)
	v.mu.RUnlock()

	if exists && fresh {
		return key, nil
	}
	if v.staticOnly {
		return nil, fmt.Errorf("unknown signing key kid %q", kid)
	}

	// Serialize JWKS refresh to avoid thundering herd under high concurrency.
	v.refreshMu.Lock()
	defer v.refreshMu.Unlock()

	// Double-check after acquiring refreshMu in case another goroutine already refreshed.
	v.mu.RLock()
	key, exists = v.keys[kid]
	fresh = !v.lastFetched.IsZero() && v.nowFunc().Sub(v.lastFetched) < v.refreshTTL
	v.mu.RUnlock()
	if exists && fresh {
		return key, nil
	}

	if err := v.refreshJWKS(ctx); err != nil {
		if exists {
			return key, nil
		}
		return nil, fmt.Errorf("JWKS fetch failed: %w", err)
	}

	v.mu.RLock()
	defer v.mu.RUnlock()
	if k, ok := v.keys[kid]; ok {
		return k, nil
	}
	return nil, fmt.Errorf("unknown signing key kid %q after refresh", kid)
}

func (v *Verifier) refreshJWKS(ctx context.Context) error {
	if v.jwksURL == "" {
		return errors.New("empty JWKS URL")
	}
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, v.jwksURL, nil)
	if err != nil {
		return err
	}
	resp, err := v.httpClient.Do(req)
	if err != nil {
		return err
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		return fmt.Errorf("JWKS endpoint returned HTTP %d", resp.StatusCode)
	}
	body, err := io.ReadAll(io.LimitReader(resp.Body, 1<<20))
	if err != nil {
		return err
	}
	var set JWKSet
	if err := json.Unmarshal(body, &set); err != nil {
		return fmt.Errorf("invalid JWKS JSON: %w", err)
	}
	return v.loadJWKSet(set)
}

func (v *Verifier) loadJWKSet(set JWKSet) error {
	parsed := make(map[string]*rsa.PublicKey, len(set.Keys))
	for _, k := range set.Keys {
		if k.Kty != "RSA" || k.Kid == "" || k.N == "" || k.E == "" {
			continue
		}
		pub, err := jwkToRSAPublicKey(k)
		if err != nil {
			return fmt.Errorf("invalid RSA JWK kid=%q: %w", k.Kid, err)
		}
		parsed[k.Kid] = pub
	}
	if len(parsed) == 0 {
		return errors.New("JWKS contains no valid RSA keys")
	}
	v.mu.Lock()
	v.keys = parsed
	v.lastFetched = v.nowFunc()
	v.mu.Unlock()
	return nil
}

func jwkToRSAPublicKey(k JWK) (*rsa.PublicKey, error) {
	nBytes, err := base64.RawURLEncoding.DecodeString(k.N)
	if err != nil {
		return nil, err
	}
	eBytes, err := base64.RawURLEncoding.DecodeString(k.E)
	if err != nil {
		return nil, err
	}
	var eInt int
	for _, b := range eBytes {
		eInt = (eInt << 8) | int(b)
	}
	if eInt <= 1 {
		return nil, errors.New("invalid RSA exponent")
	}
	return &rsa.PublicKey{
		N: new(big.Int).SetBytes(nBytes),
		E: eInt,
	}, nil
}

func audienceMatches(audClaim any, expected string) bool {
	switch a := audClaim.(type) {
	case string:
		return strings.EqualFold(strings.TrimSpace(a), expected)
	case []any:
		for _, item := range a {
			if s, ok := item.(string); ok && strings.EqualFold(strings.TrimSpace(s), expected) {
				return true
			}
		}
	}
	return false
}

// PublicKeyToJWK converts an *rsa.PublicKey into a JWK struct (useful for tests & tooling).
func PublicKeyToJWK(kid string, pub *rsa.PublicKey) JWK {
	eBytes := big.NewInt(int64(pub.E)).Bytes()
	return JWK{
		Kty: "RSA",
		Use: "sig",
		Alg: "RS256",
		Kid: kid,
		N:   base64.RawURLEncoding.EncodeToString(pub.N.Bytes()),
		E:   base64.RawURLEncoding.EncodeToString(eBytes),
	}
}
