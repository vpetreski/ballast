package io.vanja.ballast.ledger;

import io.vanja.ballast.ledger.domain.Ledger;
import io.vanja.ballast.ledger.domain.LedgerStore;
import java.time.Clock;
import java.util.Map;
import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;
import org.springframework.context.annotation.Bean;
import org.springframework.scheduling.annotation.EnableScheduling;

@SpringBootApplication
@EnableScheduling
public class LedgerApplication {
  static void main(String[] args) {
    var application = new SpringApplication(LedgerApplication.class);
    // Spring Boot reads this variable for traces and logs. Metrics would go to localhost without
    // it.
    boolean observed = System.getenv("OTEL_EXPORTER_OTLP_ENDPOINT") != null;
    application.setDefaultProperties(
        Map.of("management.otlp.metrics.export.enabled", Boolean.toString(observed)));
    application.run(args);
  }

  @Bean
  Ledger ledger(LedgerStore store) {
    return new Ledger(store);
  }

  /** The wall clock, for the produced_at of a message and nothing else. */
  @Bean
  Clock clock() {
    return Clock.systemUTC();
  }
}
