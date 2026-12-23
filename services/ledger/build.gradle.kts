import net.ltgt.gradle.errorprone.errorprone
import org.springframework.boot.gradle.plugin.SpringBootPlugin

plugins {
    java
    id("org.springframework.boot") version "4.2.1"
    id("net.ltgt.errorprone") version "5.2.0"
    id("com.diffplug.spotless") version "8.12.0"
}

java.toolchain.languageVersion = JavaLanguageVersion.of(25)

repositories { mavenCentral() }

// The generated contract classes, compiled apart so that the strict checks below judge only our own code.
val contracts by sourceSets.creating {
    java.srcDir("../../contracts/gen/java")
    java.include("**/common/**", "**/market/**", "**/dispatch/**", "**/ledger/**")
}

testing.suites {
    withType<JvmTestSuite>().configureEach { useJUnitJupiter("6.1.3") }
    // Needs a Docker socket: real Kafka and PostgreSQL.
    register<JvmTestSuite>("integrationTest") {
        dependencies {
            implementation(project())
            implementation(sourceSets.test.get().output) // the story generator
        }
        targets.configureEach { testTask { shouldRunAfter("test") } }
    }
}
configurations["integrationTestImplementation"].extendsFrom(configurations.implementation.get())
configurations["integrationTestRuntimeOnly"].extendsFrom(configurations.runtimeOnly.get())

dependencies {
    // Newer than the 4.36.2 that Spring Boot manages: generated code must never be newer than its runtime.
    val protobuf = "com.google.protobuf:protobuf-java:4.37.1"
    contracts.implementationConfigurationName(protobuf)

    implementation(platform(SpringBootPlugin.BOM_COORDINATES))
    implementation(contracts.output)
    implementation(protobuf)
    implementation("org.springframework.boot:spring-boot-starter-webmvc")
    implementation("org.springframework.boot:spring-boot-starter-jdbc")
    implementation("org.springframework.boot:spring-boot-starter-flyway")
    implementation("org.springframework.boot:spring-boot-starter-kafka") {
        // Every topic is compressed with gzip, which Java has itself.
        exclude("at.yawk.lz4")
        exclude("org.xerial.snappy")
        exclude("com.github.luben")
    }
    implementation("org.springframework.boot:spring-boot-starter-opentelemetry")
    implementation("io.opentelemetry.instrumentation:opentelemetry-logback-appender-1.0:2.34.0-alpha")
    runtimeOnly("org.flywaydb:flyway-database-postgresql")
    runtimeOnly("org.postgresql:postgresql")

    testImplementation("com.tngtech.archunit:archunit-junit6:1.5.1")

    "integrationTestImplementation"(contracts.output)
    "integrationTestImplementation"("org.testcontainers:testcontainers-kafka")
    "integrationTestImplementation"("org.testcontainers:testcontainers-postgresql")
    "integrationTestImplementation"("org.postgresql:postgresql")

    errorprone("com.google.errorprone:error_prone_core:2.54.0")
}

tasks.withType<JavaCompile>().configureEach {
    val ours = name != contracts.compileJavaTaskName
    options.errorprone.enabled = ours
    if (ours) options.compilerArgs.addAll(listOf("-Xlint:all,-processing", "-Werror"))
}

tasks.withType<Test>().configureEach {
    systemProperty("ballast.root", file("../..").path)
    testLogging { events("passed", "skipped", "failed"); exceptionFormat = org.gradle.api.tasks.testing.logging.TestExceptionFormat.FULL }
}

tasks.check { dependsOn(testing.suites.named("integrationTest")) }

tasks.bootJar { archiveFileName = "ledger.jar" }

spotless {
    java {
        target("src/*/java/**/*.java")
        googleJavaFormat("2.0.0")
    }
}
