package security

import (
	"net/url"
	"regexp"
	"strings"
)

const RedactedPlaceholder = "[REDACTED]"

var sensitiveKeyTokens = []string{
	"password",
	"passwd",
	"secret",
	"token",
	"api_key",
	"apikey",
	"private_key",
	"privatekey",
	"passphrase",
	"authorization",
	"credential",
	"access_key",
	"client_secret",
}

var (
	bearerPattern = regexp.MustCompile(`(?i)(Bearer\s+)[A-Za-z0-9\-._~+/]+=*`)
	kvSecretRe    = regexp.MustCompile(`(?i)(password|passwd|secret|token|api_key|apikey|passphrase|authorization)=([^&\s;,"']+)`)
)

// IsSensitiveKey reports whether a field/header/query key holds sensitive credential material.
func IsSensitiveKey(key string) bool {
	lower := strings.ToLower(strings.TrimSpace(key))
	for _, tok := range sensitiveKeyTokens {
		if strings.Contains(lower, tok) {
			return true
		}
	}
	return false
}

// RedactMap recursively clones and masks sensitive keys in structured log maps.
func RedactMap(in map[string]any) map[string]any {
	if in == nil {
		return nil
	}
	out := make(map[string]any, len(in))
	for k, v := range in {
		if IsSensitiveKey(k) {
			out[k] = RedactedPlaceholder
			continue
		}
		switch typed := v.(type) {
		case map[string]any:
			out[k] = RedactMap(typed)
		case string:
			out[k] = RedactString(typed)
		default:
			out[k] = v
		}
	}
	return out
}

// RedactString masks Bearer tokens, inline credential query params, and userinfo in URLs.
func RedactString(s string) string {
	if s == "" {
		return s
	}
	masked := bearerPattern.ReplaceAllString(s, "${1}"+RedactedPlaceholder)
	masked = kvSecretRe.ReplaceAllString(masked, "${1}="+RedactedPlaceholder)
	if strings.Contains(masked, "://") {
		if u, err := url.Parse(masked); err == nil {
			changed := false
			if u.User != nil {
				u.User = url.UserPassword(u.User.Username(), RedactedPlaceholder)
				changed = true
			}
			q := u.Query()
			for k := range q {
				if IsSensitiveKey(k) {
					q.Set(k, RedactedPlaceholder)
					changed = true
				}
			}
			if changed {
				u.RawQuery = q.Encode()
				masked = u.String()
			}
		}
	}
	return masked
}
