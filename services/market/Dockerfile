# Built from the repository root, because the contracts and the scenario live there.
# By hand: the same version is in global.json, and in check.yml in .github/workflows.
FROM --platform=$BUILDPLATFORM mcr.microsoft.com/dotnet/sdk:11.0.101-resolute AS build
ARG TARGETARCH
ENV DOTNET_CLI_TELEMETRY_OPTOUT=1 DOTNET_NOLOGO=1
WORKDIR /ballast/services/market
COPY contracts/gen/csharp /ballast/contracts/gen/csharp
COPY services/market .
# For one platform only: the native Kafka library of every other platform stays out of the image.
RUN --mount=type=cache,id=ballast-market-nuget,target=/root/.nuget/packages \
    dotnet restore src --locked-mode -a $TARGETARCH \
    && dotnet publish src --no-restore -a $TARGETARCH -o /app

FROM mcr.microsoft.com/dotnet/aspnet:11.0.1-resolute-chiseled
COPY --from=build /app /app
COPY scenario/island.toml /app/island.toml
# No debugger or profiler attaches here, so the runtime needs no socket in /tmp.
ENV ASPNETCORE_HTTP_PORTS=7470 DOTNET_EnableDiagnostics=0
USER 10001:10001
EXPOSE 7470
ENTRYPOINT ["dotnet", "/app/market.dll"]
