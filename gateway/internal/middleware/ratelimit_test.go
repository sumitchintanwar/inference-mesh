package middleware

import (
	"net/http"
	"net/http/httptest"
	"testing"
)

func TestRateLimit_NormalAndBurstTraffic(t *testing.T) {
	limiter := NewRateLimiter(5.0, 5) // 5 req/s, burst 5
	middleware := RateLimit(limiter)

	handler := middleware(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.WriteHeader(http.StatusOK)
	}))

	req := httptest.NewRequest("GET", "/", nil)
	req.Header.Set("Authorization", "Bearer key1")

	// Consume the entire burst correctly
	for i := 0; i < 5; i++ {
		rr := httptest.NewRecorder()
		handler.ServeHTTP(rr, req)
		if status := rr.Code; status != http.StatusOK {
			t.Errorf("handler returned wrong status code for request %d: got %v want %v", i, status, http.StatusOK)
		}
	}

	// 6th concurrent request should hit the limit immediately
	rr := httptest.NewRecorder()
	handler.ServeHTTP(rr, req)
	if status := rr.Code; status != http.StatusTooManyRequests {
		t.Errorf("handler should reject request with 429: got %v", status)
	}
	if retry := rr.Header().Get("Retry-After"); retry != "1" {
		t.Errorf("expected Retry-After header: got %v want 1", retry)
	}
}

func TestRateLimit_MultipleAPIKeys(t *testing.T) {
	limiter := NewRateLimiter(2.0, 2)
	middleware := RateLimit(limiter)
	
	handler := middleware(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.WriteHeader(http.StatusOK)
	}))

	// key1 exhausts its personal burst limit
	req1 := httptest.NewRequest("GET", "/", nil)
	req1.Header.Set("Authorization", "Bearer key1")
	for i := 0; i < 2; i++ {
		rr := httptest.NewRecorder()
		handler.ServeHTTP(rr, req1)
	}
	rrExhausted := httptest.NewRecorder()
	handler.ServeHTTP(rrExhausted, req1)
	if rrExhausted.Code != http.StatusTooManyRequests {
		t.Errorf("key1 should be exhausted and receive 429")
	}

	// key2 should have its own separate bucket and full burst available
	req2 := httptest.NewRequest("GET", "/", nil)
	req2.Header.Set("Authorization", "Bearer key2")
	rrKey2 := httptest.NewRecorder()
	handler.ServeHTTP(rrKey2, req2)
	if rrKey2.Code != http.StatusOK {
		t.Errorf("key2 should be independently allowed: got %v", rrKey2.Code)
	}
}

func TestRateLimit_MissingHeader(t *testing.T) {
	limiter := NewRateLimiter(5.0, 5)
	middleware := RateLimit(limiter)
	
	handler := middleware(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.WriteHeader(http.StatusOK)
	}))

	req := httptest.NewRequest("GET", "/", nil)
	rr := httptest.NewRecorder()
	handler.ServeHTTP(rr, req)

	// Missing header should bypass rate limiter cleanly (Auth middleware drops these anyway)
	if rr.Code != http.StatusOK {
		t.Errorf("expected OK for missing header, got %v", rr.Code)
	}
}
