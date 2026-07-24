package config

import (
	"os"
	"strconv"
	"strings"
)

type Config struct {
	Port          string
	APIKeys       map[string]bool
	WorkerService string
	RateLimit     float64
	RateBurst     int
	LogLevel      string
}

func Load() *Config {
	port := os.Getenv("PORT")
	if port == "" {
		port = "8080"
	}

	apiKeysRaw := os.Getenv("API_KEYS")
	apiKeys := make(map[string]bool)
	for _, key := range strings.Split(apiKeysRaw, ",") {
		if key != "" {
			apiKeys[strings.TrimSpace(key)] = true
		}
	}

	workerService := os.Getenv("WORKER_SERVICE")
	if workerService == "" {
		workerService = "dns:///worker-service:50061"
	}

	rateLimitStr := os.Getenv("RATE_LIMIT")
	rateLimit, err := strconv.ParseFloat(rateLimitStr, 64)
	if err != nil || rateLimit <= 0 {
		rateLimit = 10.0 // Default 10 requests per second
	}

	rateBurstStr := os.Getenv("RATE_BURST")
	rateBurst, err := strconv.Atoi(rateBurstStr)
	if err != nil || rateBurst <= 0 {
		rateBurst = 20 // Default burst tolerance of 20
	}

	logLevel := os.Getenv("LOG_LEVEL")
	if logLevel == "" {
		logLevel = "INFO"
	}

	return &Config{
		Port:          port,
		APIKeys:       apiKeys,
		WorkerService: workerService,
		RateLimit:     rateLimit,
		RateBurst:     rateBurst,
		LogLevel:      logLevel,
	}
}
