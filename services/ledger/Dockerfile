# Built from the repository root: docker build -f services/ledger/Dockerfile .
FROM --platform=$BUILDPLATFORM gradle:9.8.1-jdk25 AS build
WORKDIR /ballast/services/ledger
COPY contracts/gen/java /ballast/contracts/gen/java
COPY services/ledger/settings.gradle.kts services/ledger/build.gradle.kts ./
COPY services/ledger/src/main src/main
RUN --mount=type=cache,id=ballast-ledger-gradle,target=/home/gradle/.gradle \
    GRADLE_USER_HOME=/home/gradle/.gradle gradle --no-daemon --console=plain bootJar
RUN java -Djarmode=tools -jar build/libs/ledger.jar extract --destination /app

FROM eclipse-temurin:25.0.5.1_2-jre-ubi10-minimal
COPY --from=build /app /app
# glibc keeps a pool of memory per thread and core; two are enough and keep the process small.
ENV MALLOC_ARENA_MAX=2
USER 10001
EXPOSE 7480
# A small heap, the simplest collector and only the fast compiler: the time goes to PostgreSQL and Kafka, not to Java.
# Out of memory means stop and be restarted, never limp on.
ENTRYPOINT ["java", "-Xmx144m", "-XX:+UseSerialGC", "-XX:+UseCompactObjectHeaders", "-XX:TieredStopAtLevel=1", "-XX:+ExitOnOutOfMemoryError", "-jar", "/app/ledger.jar"]
