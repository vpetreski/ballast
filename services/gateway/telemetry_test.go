package main

import (
	"bytes"
	"context"
	"net/http"
	"net/http/httptest"
	"strings"
	"sync"
	"testing"

	"go.opentelemetry.io/otel"
)

func TestTelemetryIsSilentUnlessAskedFor(t *testing.T) {
	var mu sync.Mutex
	got := map[string]bool{}
	collector := httptest.NewServer(http.HandlerFunc(func(_ http.ResponseWriter, r *http.Request) {
		mu.Lock()
		defer mu.Unlock()
		got[r.URL.Path] = true
	}))
	defer collector.Close()
	use := func(endpoint string) string {
		t.Setenv("OTEL_EXPORTER_OTLP_ENDPOINT", endpoint)
		var out bytes.Buffer
		log, flush, err := startTelemetry(context.Background(), &out)
		if err != nil {
			t.Fatal(err)
		}
		log.Info("hello")
		testMetrics(t).rejected(badSignature)
		_, span := otel.Tracer(scope).Start(context.Background(), "test")
		span.End()
		if err := flush(context.Background()); err != nil {
			t.Error(err)
		}
		return out.String()
	}
	if line := use(""); len(got) != 0 || !strings.HasPrefix(line, `{"ts":"`) || !strings.Contains(line, `"level":"INFO","msg":"hello","service":"gateway"}`) {
		t.Fatalf("sent %v, wrote %s", got, line)
	}
	use(collector.URL)
	for _, path := range []string{"/v1/traces", "/v1/metrics", "/v1/logs"} {
		if !got[path] {
			t.Errorf("nothing was sent to %s", path)
		}
	}
}
