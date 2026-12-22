package io.vanja.ballast.ledger.adapter;

import ch.qos.logback.classic.Logger;
import io.opentelemetry.api.OpenTelemetry;
import io.opentelemetry.instrumentation.logback.appender.v1_0.OpenTelemetryAppender;
import org.slf4j.LoggerFactory;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.stereotype.Component;

/**
 * Spring Boot exports OpenTelemetry logs but leaves it to us to hand it the lines Logback writes.
 */
@Component
@ConditionalOnProperty("OTEL_EXPORTER_OTLP_ENDPOINT")
class LogExport {
  LogExport(OpenTelemetry telemetry) {
    Logger root = (Logger) LoggerFactory.getLogger(Logger.ROOT_LOGGER_NAME);
    OpenTelemetryAppender appender = new OpenTelemetryAppender();
    appender.setContext(root.getLoggerContext());
    appender.setOpenTelemetry(telemetry);
    appender.start();
    root.addAppender(appender);
  }
}
