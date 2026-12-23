# Built from the repository root, because the generated contracts and the scenario live there.
FROM gradle:9.9.4-jdk25 AS build
WORKDIR /src
COPY contracts/gen/java contracts/gen/java
COPY contracts/gen/kotlin contracts/gen/kotlin
COPY services/dispatch services/dispatch
WORKDIR /src/services/dispatch
RUN --mount=type=cache,id=ballast-dispatch-gradle,sharing=locked,target=/home/gradle/.gradle gradle --no-daemon --console=plain --quiet installDist

FROM eclipse-temurin:25.0.5.1_2-jre-ubi10-minimal
COPY --from=build /src/services/dispatch/build/install/dispatch/lib /app/lib
COPY scenario/island.toml /app/island.toml
USER 10001:10001
EXPOSE 7430
ENTRYPOINT ["java", "-XX:+UseSerialGC", "-XX:MaxRAMPercentage=60", "-cp", "/app/lib/*", "io.vanja.ballast.dispatch.MainKt"]
