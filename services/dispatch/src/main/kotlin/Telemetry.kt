package io.vanja.ballast.dispatch

import ch.qos.logback.classic.spi.ILoggingEvent
import ch.qos.logback.classic.spi.ThrowableProxyUtil
import ch.qos.logback.core.AppenderBase
import io.opentelemetry.api.OpenTelemetry
import io.opentelemetry.api.common.AttributeKey
import io.opentelemetry.api.common.Attributes
import io.opentelemetry.api.logs.Severity
import io.opentelemetry.api.trace.Span
import io.opentelemetry.api.trace.propagation.W3CTraceContextPropagator
import io.opentelemetry.context.Context
import io.opentelemetry.context.propagation.TextMapGetter
import io.opentelemetry.sdk.autoconfigure.AutoConfiguredOpenTelemetrySdk
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.slf4j.Logger
import org.slf4j.LoggerFactory

val log: Logger = LoggerFactory.getLogger("dispatch")

fun Logger.say(
    message: String,
    vararg fields: Pair<String, Any?>,
) = fields.fold(atInfo()) { event, (key, value) -> event.addKeyValue(key, value) }.log(message)

/** Traces, metrics and logs over OTLP when the platform asks for them, and nothing at all when it does not. */
object Telemetry {
    val otel: OpenTelemetry =
        if (System.getenv("OTEL_EXPORTER_OTLP_ENDPOINT").isNullOrEmpty()) {
            OpenTelemetry.noop()
        } else {
            AutoConfiguredOpenTelemetrySdk
                .builder()
                .addPropertiesSupplier {
                    mapOf("otel.service.name" to "dispatch", "otel.exporter.otlp.protocol" to "http/protobuf")
                }.build()
                .openTelemetrySdk
        }

    private val tracer = otel.getTracer("dispatch")
    private val setAside = otel.getMeter("dispatch").counterBuilder("dispatch.inputs.set_aside").build()

    @Volatile var committedW = 0L

    @Volatile var confirmedW = 0L

    init {
        val meter = otel.getMeter("dispatch")
        meter
            .gaugeBuilder("dispatch.committed")
            .setUnit("W")
            .ofLongs()
            .buildWithCallback { it.record(committedW) }
        meter
            .gaugeBuilder("dispatch.confirmed")
            .setUnit("W")
            .ofLongs()
            .buildWithCallback { it.record(confirmedW) }
    }

    fun setAside(reason: String) = setAside.add(1, Attributes.of(AttributeKey.stringKey("reason"), reason))

    const val AWARD = "ballast.award_id"
    const val EVENT = "ballast.event_id"

    /** A new trace for a new step of the story about one award or event, linked to the one that caused it. */
    fun <T> step(
        name: String,
        about: Pair<String, String>,
        cause: String?,
        work: () -> T,
    ): T {
        val span =
            tracer
                .spanBuilder(name)
                .setNoParent()
                .setAttribute(about.first, about.second)
                .addLink(before(cause))
                .startSpan()
        return try {
            span.makeCurrent().use { work() }
        } finally {
            span.end()
        }
    }

    /** The current step turns out to be about this too. */
    fun alsoAbout(
        about: Pair<String, String>,
        cause: String?,
    ) {
        Span.current().setAttribute(about.first, about.second).addLink(before(cause))
    }

    private fun before(cause: String?) =
        Span.fromContext(W3CTraceContextPropagator.getInstance().extract(Context.root(), cause, FromHeader)).spanContext

    /** The current step as a W3C header value, for messages that leave later through the outbox. */
    fun traceparent(): String? =
        buildMap {
            W3CTraceContextPropagator.getInstance().inject(Context.current(), this) { map, key, value -> map?.put(key, value) }
        }["traceparent"]

    private object FromHeader : TextMapGetter<String> {
        override fun get(
            carrier: String?,
            key: String,
        ) = carrier.takeIf { key == "traceparent" }
    }
}

/** One JSON object per line on standard output, and the same record over OTLP. */
class JsonLines : AppenderBase<ILoggingEvent>() {
    override fun append(event: ILoggingEvent) {
        val fields = event.keyValuePairs.orEmpty()
        println(
            buildJsonObject {
                put("ts", event.instant.toString())
                put("level", event.level.levelStr.lowercase())
                put("service", "dispatch")
                put("msg", event.formattedMessage)
                for (field in fields) {
                    val value = field.value
                    if (value is Number) put(field.key, value) else put(field.key, value?.toString())
                }
                event.throwableProxy?.let { put("error", ThrowableProxyUtil.asString(it)) }
            },
        )
        val record = Telemetry.otel.logsBridge["dispatch"].logRecordBuilder()
        for (field in fields) record.setAttribute(AttributeKey.stringKey(field.key), field.value.toString())
        record
            .setSeverity(runCatching { Severity.valueOf(event.level.levelStr) }.getOrDefault(Severity.INFO))
            .setBody(event.formattedMessage)
            .emit()
    }
}
