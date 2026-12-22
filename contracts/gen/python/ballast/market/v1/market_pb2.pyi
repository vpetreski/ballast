from ballast.common.v1 import meta_pb2 as _meta_pb2
from google.protobuf.internal import containers as _containers
from google.protobuf import descriptor as _descriptor
from google.protobuf import message as _message
from collections.abc import Iterable as _Iterable, Mapping as _Mapping
from typing import Any as _Any, ClassVar as _ClassVar, Optional as _Optional, Union as _Union

DESCRIPTOR: _descriptor.FileDescriptor

class AvailabilityForecast(_message.Message):
    __slots__ = ("meta", "scope", "period_start_us", "period_end_us", "quantiles", "model_version")
    META_FIELD_NUMBER: _ClassVar[int]
    SCOPE_FIELD_NUMBER: _ClassVar[int]
    PERIOD_START_US_FIELD_NUMBER: _ClassVar[int]
    PERIOD_END_US_FIELD_NUMBER: _ClassVar[int]
    QUANTILES_FIELD_NUMBER: _ClassVar[int]
    MODEL_VERSION_FIELD_NUMBER: _ClassVar[int]
    meta: _meta_pb2.Meta
    scope: str
    period_start_us: int
    period_end_us: int
    quantiles: _containers.RepeatedCompositeFieldContainer[PowerQuantile]
    model_version: str
    def __init__(self, meta: _Optional[_Union[_meta_pb2.Meta, _Mapping[_Any, _Any]]] = ..., scope: _Optional[str] = ..., period_start_us: _Optional[int] = ..., period_end_us: _Optional[int] = ..., quantiles: _Optional[_Iterable[_Union[PowerQuantile, _Mapping[_Any, _Any]]]] = ..., model_version: _Optional[str] = ...) -> None: ...

class PowerQuantile(_message.Message):
    __slots__ = ("probability_milli", "power_w")
    PROBABILITY_MILLI_FIELD_NUMBER: _ClassVar[int]
    POWER_W_FIELD_NUMBER: _ClassVar[int]
    probability_milli: int
    power_w: int
    def __init__(self, probability_milli: _Optional[int] = ..., power_w: _Optional[int] = ...) -> None: ...

class Award(_message.Message):
    __slots__ = ("meta", "award_id", "period_start_us", "period_end_us", "awarded_w", "availability_price_micros_per_mw_h", "utilisation_price_micros_per_mwh", "currency")
    META_FIELD_NUMBER: _ClassVar[int]
    AWARD_ID_FIELD_NUMBER: _ClassVar[int]
    PERIOD_START_US_FIELD_NUMBER: _ClassVar[int]
    PERIOD_END_US_FIELD_NUMBER: _ClassVar[int]
    AWARDED_W_FIELD_NUMBER: _ClassVar[int]
    AVAILABILITY_PRICE_MICROS_PER_MW_H_FIELD_NUMBER: _ClassVar[int]
    UTILISATION_PRICE_MICROS_PER_MWH_FIELD_NUMBER: _ClassVar[int]
    CURRENCY_FIELD_NUMBER: _ClassVar[int]
    meta: _meta_pb2.Meta
    award_id: str
    period_start_us: int
    period_end_us: int
    awarded_w: int
    availability_price_micros_per_mw_h: int
    utilisation_price_micros_per_mwh: int
    currency: str
    def __init__(self, meta: _Optional[_Union[_meta_pb2.Meta, _Mapping[_Any, _Any]]] = ..., award_id: _Optional[str] = ..., period_start_us: _Optional[int] = ..., period_end_us: _Optional[int] = ..., awarded_w: _Optional[int] = ..., availability_price_micros_per_mw_h: _Optional[int] = ..., utilisation_price_micros_per_mwh: _Optional[int] = ..., currency: _Optional[str] = ...) -> None: ...
