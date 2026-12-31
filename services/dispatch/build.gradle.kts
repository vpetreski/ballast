import org.jetbrains.kotlin.gradle.dsl.JvmTarget

plugins {
    kotlin("jvm") version "2.5.0"
    application
}

val linter = configurations.create("linter")

dependencies {
    implementation(project(":contracts"))
    implementation("io.ktor:ktor-server-cio:3.6.3")
    implementation("org.jetbrains.kotlinx:kotlinx-serialization-json:1.13.0")
    implementation("org.jetbrains.kotlinx:kotlinx-collections-immutable:0.5.2")
    implementation("org.apache.kafka:kafka-clients:4.4.0") {
        // Every topic is compressed with gzip, which Java has itself.
        exclude("at.yawk.lz4")
        exclude("org.xerial.snappy")
        exclude("com.github.luben")
    }
    implementation("org.postgresql:postgresql:42.7.15")
    implementation("org.flywaydb:flyway-database-postgresql:13.15.0")
    implementation("ch.qos.logback:logback-classic:1.6.10")
    implementation("io.opentelemetry:opentelemetry-sdk-extension-autoconfigure:1.69.1")
    implementation("io.opentelemetry:opentelemetry-exporter-otlp:1.69.1")

    testImplementation("io.kotest:kotest-runner-junit6:6.3.0")
    testImplementation("io.kotest:kotest-property:6.3.0")
    testImplementation("org.testcontainers:testcontainers-kafka:2.0.5")
    testImplementation("org.testcontainers:testcontainers-postgresql:2.0.5")

    linter("io.github.ktlint.core:ktlint-cli:2.0.0")
}

kotlin.compilerOptions {
    jvmTarget = JvmTarget.JVM_25
    allWarningsAsErrors = true
    progressiveMode = true
}
// Main code only: in the test lambdas this checker calls reassigned variables "never written to".
tasks.compileKotlin { compilerOptions.extraWarnings = true }
tasks.withType<JavaCompile> { options.release = 25 }

// What dispatch publishes is judged by the ledger's own rules, which are plain Java without a dependency.
sourceSets.test {
    java.srcDirs("../ledger/src/main/java", "../ledger/src/test/java")
    java.include("**/ledger/domain/*.java")
    java.exclude("**/*Test.java")
}

application { mainClass = "io.vanja.ballast.dispatch.MainKt" }

tasks.test {
    useJUnitPlatform()
    inputs.files("../../spec/traces.txt", "../../conformance/vectors", "../../scenario/island.toml")
    testLogging {
        events("passed", "failed", "skipped")
        exceptionFormat = org.gradle.api.tasks.testing.logging.TestExceptionFormat.FULL
    }
}

fun ktlint(
    name: String,
    vararg arguments: String,
) = tasks.register<JavaExec>(name) {
    classpath = linter
    mainClass = "io.github.ktlint.core.Main"
    args(*arguments, "src/**/*.kt", "**/*.gradle.kts")
}
val lint = ktlint("ktlint")
ktlint("ktlintFormat", "--format")
tasks.check { dependsOn(lint) }
