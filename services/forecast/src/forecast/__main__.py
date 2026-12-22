"""The HTTP side, and the wiring."""

import os
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

import uvicorn
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, ConfigDict

from forecast import telemetry
from forecast.desk import FLEET, PERIOD_US, Published
from forecast.model import Model
from forecast.service import Service, View

type Flag = Literal[
    "homes_missing", "fewer_eligible_than_in_training", "more_eligible_than_in_training", "grid_event_open"
]


class Answer(BaseModel):
    model_config = ConfigDict(frozen=True)


class Quantile(Answer):
    probability_milli: int
    power_w: int


class Scope(Answer):
    scope: str
    quantiles: list[Quantile]


class Inputs(Answer):
    homes_expected: int
    homes_known: int
    homes_eligible: int
    rated_w: int
    eligible_w: int
    eligible_share: float
    eligible_share_in_training: tuple[float, float]
    messages_rejected: int


class Sent(Answer):
    """The fleet's forecast as it was last published: the one the market has seen."""

    message_id: str
    event_time_us: int
    model_version: str
    quantiles: list[Quantile]


class Forecast(Answer):
    """What the fleet could promise now. Only the fleet's quantiles are bid; those of the districts do not add up."""

    period_start_us: int
    period_end_us: int
    model_version: str
    fleet: Scope
    districts: list[Scope]
    inputs: Inputs
    flags: list[Flag]
    published: Sent | None


class Health(Answer):
    status: Literal["ok"] = "ok"
    service: Literal["forecast"] = "forecast"


def answer(view: View, service: Service) -> Forecast:
    def scope(name: str) -> Scope:
        return Scope(scope=name, quantiles=listed(view.scopes[name].pairs()))

    low, high = view.trained_share
    flags: dict[Flag, bool] = {
        "homes_missing": view.known < service.expected,
        "fewer_eligible_than_in_training": view.eligible_share < low,
        "more_eligible_than_in_training": view.eligible_share > high,
        "grid_event_open": view.event_open,
    }
    return Forecast(
        period_start_us=view.start_us,
        period_end_us=view.start_us + PERIOD_US,
        model_version=service.model.version,
        fleet=scope(FLEET),
        districts=[scope(name) for name in view.scopes if name != FLEET],
        inputs=Inputs(
            homes_expected=service.expected,
            homes_known=view.known,
            homes_eligible=view.eligible,
            rated_w=view.known_w,
            eligible_w=view.eligible_w,
            eligible_share=round(view.eligible_share, 4),
            eligible_share_in_training=view.trained_share,
            messages_rejected=service.rejected,
        ),
        flags=[flag for flag, raised in flags.items() if raised],
        published=None if view.published is None else sent(view.published),
    )


def sent(p: Published) -> Sent:
    return Sent(
        message_id=p.message_id, event_time_us=p.at_us, model_version=p.model_version, quantiles=listed(p.quantiles)
    )


def listed(pairs: tuple[tuple[int, int], ...]) -> list[Quantile]:
    return [Quantile(probability_milli=p, power_w=w) for p, w in pairs]


def http(service: Service, at_end: Callable[[], None]) -> FastAPI:
    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        service.start()
        yield
        service.stop()
        at_end()  # here, because uvicorn dies of the signal that stopped it and nothing after it would run

    app = FastAPI(title="ballast forecast", lifespan=lifespan)

    @app.get("/healthz")
    def healthz() -> Health:
        if not service.healthy:
            raise HTTPException(503, "Kafka has not been read to the end, or no longer answers")
        return Health()

    @app.get("/v1/forecast")
    def forecast() -> Forecast:
        if service.view is None:
            raise HTTPException(503, "no home or no clock seen yet")
        return answer(service.view, service)

    return app


def main() -> None:
    service = Service(
        model=Model.load(Path("model/model.json")),
        expected=int(os.environ.get("BALLAST_HOMES", "50")),
        brokers=os.environ.get("KAFKA_BROKERS", "kafka:9092"),
        publish_districts=os.environ.get("FORECAST_PUBLISH_DISTRICTS", "yes") == "yes",
    )

    def seen(read: Callable[[View], float]) -> Callable[[], float | None]:
        return lambda: None if service.view is None else read(service.view)

    stop_telemetry = telemetry.start()
    telemetry.gauge("forecast.fleet.p10", "W", seen(lambda v: v.scopes[FLEET].p10_w))
    telemetry.gauge("forecast.eligible.share", "1", seen(lambda v: v.eligible_share))
    telemetry.gauge("forecast.homes.known", "{home}", seen(lambda v: v.known))
    telemetry.gauge("forecast.messages.rejected", "{message}", lambda: service.rejected)
    telemetry.log("info", "starting", model_version=service.model.version, homes_expected=service.expected)
    host, port = "0.0.0.0", int(os.environ.get("PORT", "7450"))  # noqa: S104 - in a container
    uvicorn.run(http(service, stop_telemetry), host=host, port=port, log_level="warning", access_log=False)


if __name__ == "__main__":
    main()
