package security

import (
	"encoding/json"
	"regexp"
	"strings"
)

const RedactedValue = "[REDACTED]"

var (
	reBearerToken = regexp.MustCompile(`(?i)(Bearer\s+)[A-Za-z0-9\-._~+/]+=*`)
	reJWT         = regexp.MustCompile(`eyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}`)
	reURLCreds    = regexp.MustCompile(`([a-zA-Z][a-zA-Z0-9+.-]*://)([^:@/\s]+):([^@/\s]+)@`)
	reEmail       = regexp.MustCompile(`[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}`)
	reCNPhone     = regexp.MustCompile(`\b1[3-9]\d{9}\b`)
	reCNIDCard    = regexp.MustCompile(`\b[1-9]\d{5}(?:19|20)\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])\d{3}[\dXx]\b`)
	reSecretKV    = regexp.MustCompile(`(?i)((?:password|passwd|secret|api[_-]?key|access[_-]?key|token|authorization)\s*[:=]\s*["']?)([^"'\s,;}{]+)`)
)

var sensitiveKeys = []string{
	"password",
	"passwd",
	"secret",
	"token",
	"api_key",
	"apikey",
	"access_key",
	"private_key",
	"authorization",
	"cookie",
	"set-cookie",
	"x-api-key",
	"credit_card",
	"id_card",
	"ssn",
	"phone",
	"mobile",
	"email",
}

// IsSensitiveKey returns true if a JSON/header key name should be redacted.
func IsSensitiveKey(key string) bool {
	lower := strings.ToLower(strings.TrimSpace(key))
	for _, s := range sensitiveKeys {
		if lower == s || strings.Contains(lower, s) {
			return true
		}
	}
	return false
}

// RedactString scrubs PII and secret patterns from arbitrary text/logs.
func RedactString(input string) string {
	if input == "" {
		return ""
	}
	out := reURLCreds.ReplaceAllString(input, "${1}"+RedactedValue+":"+RedactedValue+"@")
	out = reBearerToken.ReplaceAllString(out, "${1}"+RedactedValue)
	out = reJWT.ReplaceAllString(out, RedactedValue)
	out = reSecretKV.ReplaceAllString(out, "${1}"+RedactedValue)
	out = reCNIDCard.ReplaceAllString(out, RedactedValue)
	out = reCNPhone.ReplaceAllString(out, RedactedValue)
	out = reEmail.ReplaceAllString(out, RedactedValue)
	return out
}

// RedactHeaders returns a copy of headers with sensitive values redacted.
func RedactHeaders(headers map[string]string) map[string]string {
	if len(headers) == 0 {
		return map[string]string{}
	}
	clean := make(map[string]string, len(headers))
	for k, v := range headers {
		if IsSensitiveKey(k) {
			clean[k] = RedactedValue
		} else {
			clean[k] = RedactString(v)
		}
	}
	return clean
}

// RedactJSON recursively scrubs sensitive keys and inline PII/secrets from JSON bytes.
func RedactJSON(raw json.RawMessage) json.RawMessage {
	if len(raw) == 0 {
		return json.RawMessage(`{}`)
	}
	var parsed any
	if err := json.Unmarshal(raw, &parsed); err != nil {
		b, _ := json.Marshal(RedactString(string(raw)))
		return b
	}
	redacted := redactValue(parsed)
	b, err := json.Marshal(redacted)
	if err != nil {
		return json.RawMessage(`{}`)
	}
	return b
}

func redactValue(v any) any {
	switch val := v.(type) {
	case map[string]any:
		out := make(map[string]any, len(val))
		for k, child := range val {
			if IsSensitiveKey(k) {
				out[k] = RedactedValue
			} else {
				out[k] = redactValue(child)
			}
		}
		return out
	case []any:
		out := make([]any, len(val))
		for i, child := range val {
			out[i] = redactValue(child)
		}
		return out
	case string:
		return RedactString(val)
	default:
		return val
	}
}
