package io.vanja.ballast.ledger.adapter;

import ch.qos.logback.classic.pattern.ThrowableProxyConverter;
import ch.qos.logback.classic.spi.ILoggingEvent;
import org.slf4j.event.KeyValuePair;
import org.springframework.boot.json.JsonWriter;
import org.springframework.boot.logging.structured.StructuredLogFormatter;

/**
 * One JSON object per line, with the field names every Ballast service uses. Created by Spring
 * Boot's logging system.
 */
public final class JsonLines implements StructuredLogFormatter<ILoggingEvent> {
  private static final JsonWriter.PairExtractor<KeyValuePair> PAIR =
      JsonWriter.PairExtractor.of(pair -> pair.key, pair -> pair.value);

  private final ThrowableProxyConverter stack = new ThrowableProxyConverter();

  private final JsonWriter<ILoggingEvent> writer =
      JsonWriter.<ILoggingEvent>of(
              line -> {
                line.add("ts", event -> event.getInstant().toString());
                line.add("level", event -> event.getLevel().toString());
                line.add("service", "ledger");
                line.add("msg", ILoggingEvent::getFormattedMessage);
                line.add("logger", ILoggingEvent::getLoggerName);
                line.addMapEntries(ILoggingEvent::getMDCPropertyMap);
                line.from(ILoggingEvent::getKeyValuePairs)
                    .whenNotNull()
                    .usingExtractedPairs(Iterable::forEach, PAIR);
                line.add("error", stack::convert).whenHasLength();
              })
          .withNewLineAtEnd();

  public JsonLines() {
    stack.start();
  }

  @Override
  public String format(ILoggingEvent event) {
    return writer.writeToString(event);
  }
}
