from ballast.common.v1 import meta_pb2 as _meta_pb2
from google.protobuf.internal import containers as _containers
from google.protobuf.internal import enum_type_wrapper as _enum_type_wrapper
from google.protobuf import descriptor as _descriptor
from google.protobuf import message as _message
from collections.abc import Iterable as _Iterable, Mapping as _Mapping
from typing import Any as _Any, ClassVar as _ClassVar, Optional as _Optional, Union as _Union

DESCRIPTOR: _descriptor.FileDescriptor

class DeviceHealth(int, metaclass=_enum_type_wrapper.EnumTypeWrapper):
    __slots__ = ()
    DEVICE_HEALTH_UNSPECIFIED: _ClassVar[DeviceHealth]
    DEVICE_HEALTH_OK: _ClassVar[DeviceHealth]
    DEVICE_HEALTH_DEGRADED: _ClassVar[DeviceHealth]
    DEVICE_HEALTH_FAULT: _ClassVar[DeviceHealth]

class AckOutcome(int, metaclass=_enum_type_wrapper.EnumTypeWrapper):
    __slots__ = ()
    ACK_OUTCOME_UNSPECIFIED: _ClassVar[AckOutcome]
    ACK_OUTCOME_ACCEPTED: _ClassVar[AckOutcome]
    ACK_OUTCOME_REJECTED_STALE: _ClassVar[AckOutcome]
    ACK_OUTCOME_REJECTED_EXPIRED: _ClassVar[AckOutcome]
    ACK_OUTCOME_REJECTED_SIGNATURE: _ClassVar[AckOutcome]
    ACK_OUTCOME_REJECTED_CAPACITY: _ClassVar[AckOutcome]
DEVICE_HEALTH_UNSPECIFIED: DeviceHealth
DEVICE_HEALTH_OK: DeviceHealth
DEVICE_HEALTH_DEGRADED: DeviceHealth
DEVICE_HEALTH_FAULT: DeviceHealth
ACK_OUTCOME_UNSPECIFIED: AckOutcome
ACK_OUTCOME_ACCEPTED: AckOutcome
ACK_OUTCOME_REJECTED_STALE: AckOutcome
ACK_OUTCOME_REJECTED_EXPIRED: AckOutcome
ACK_OUTCOME_REJECTED_SIGNATURE: AckOutcome
ACK_OUTCOME_REJECTED_CAPACITY: AckOutcome

class DeviceState(_message.Message):
    __slots__ = ("meta", "device_id", "district_id", "rated_power_w", "capacity_j", "stored_j", "household_floor_j", "health", "armed_epoch", "armed_version")
    META_FIELD_NUMBER: _ClassVar[int]
    DEVICE_ID_FIELD_NUMBER: _ClassVar[int]
    DISTRICT_ID_FIELD_NUMBER: _ClassVar[int]
    RATED_POWER_W_FIELD_NUMBER: _ClassVar[int]
    CAPACITY_J_FIELD_NUMBER: _ClassVar[int]
    STORED_J_FIELD_NUMBER: _ClassVar[int]
    HOUSEHOLD_FLOOR_J_FIELD_NUMBER: _ClassVar[int]
    HEALTH_FIELD_NUMBER: _ClassVar[int]
    ARMED_EPOCH_FIELD_NUMBER: _ClassVar[int]
    ARMED_VERSION_FIELD_NUMBER: _ClassVar[int]
    meta: _meta_pb2.Meta
    device_id: str
    district_id: str
    rated_power_w: int
    capacity_j: int
    stored_j: int
    household_floor_j: int
    health: DeviceHealth
    armed_epoch: int
    armed_version: int
    def __init__(self, meta: _Optional[_Union[_meta_pb2.Meta, _Mapping[_Any, _Any]]] = ..., device_id: _Optional[str] = ..., district_id: _Optional[str] = ..., rated_power_w: _Optional[int] = ..., capacity_j: _Optional[int] = ..., stored_j: _Optional[int] = ..., household_floor_j: _Optional[int] = ..., health: _Optional[_Union[DeviceHealth, str]] = ..., armed_epoch: _Optional[int] = ..., armed_version: _Optional[int] = ...) -> None: ...

class Reading(_message.Message):
    __slots__ = ("meta", "device_id", "district_id", "sequence", "frequency_uhz", "power_w", "stored_j")
    META_FIELD_NUMBER: _ClassVar[int]
    DEVICE_ID_FIELD_NUMBER: _ClassVar[int]
    DISTRICT_ID_FIELD_NUMBER: _ClassVar[int]
    SEQUENCE_FIELD_NUMBER: _ClassVar[int]
    FREQUENCY_UHZ_FIELD_NUMBER: _ClassVar[int]
    POWER_W_FIELD_NUMBER: _ClassVar[int]
    STORED_J_FIELD_NUMBER: _ClassVar[int]
    meta: _meta_pb2.Meta
    device_id: str
    district_id: str
    sequence: int
    frequency_uhz: int
    power_w: int
    stored_j: int
    def __init__(self, meta: _Optional[_Union[_meta_pb2.Meta, _Mapping[_Any, _Any]]] = ..., device_id: _Optional[str] = ..., district_id: _Optional[str] = ..., sequence: _Optional[int] = ..., frequency_uhz: _Optional[int] = ..., power_w: _Optional[int] = ..., stored_j: _Optional[int] = ...) -> None: ...

class EvidenceSample(_message.Message):
    __slots__ = ("at_us", "frequency_uhz", "power_w")
    AT_US_FIELD_NUMBER: _ClassVar[int]
    FREQUENCY_UHZ_FIELD_NUMBER: _ClassVar[int]
    POWER_W_FIELD_NUMBER: _ClassVar[int]
    at_us: int
    frequency_uhz: int
    power_w: int
    def __init__(self, at_us: _Optional[int] = ..., frequency_uhz: _Optional[int] = ..., power_w: _Optional[int] = ...) -> None: ...

class Evidence(_message.Message):
    __slots__ = ("meta", "device_id", "district_id", "award_id", "epoch", "version", "from_us", "to_us", "delivered_j", "samples", "signature")
    META_FIELD_NUMBER: _ClassVar[int]
    DEVICE_ID_FIELD_NUMBER: _ClassVar[int]
    DISTRICT_ID_FIELD_NUMBER: _ClassVar[int]
    AWARD_ID_FIELD_NUMBER: _ClassVar[int]
    EPOCH_FIELD_NUMBER: _ClassVar[int]
    VERSION_FIELD_NUMBER: _ClassVar[int]
    FROM_US_FIELD_NUMBER: _ClassVar[int]
    TO_US_FIELD_NUMBER: _ClassVar[int]
    DELIVERED_J_FIELD_NUMBER: _ClassVar[int]
    SAMPLES_FIELD_NUMBER: _ClassVar[int]
    SIGNATURE_FIELD_NUMBER: _ClassVar[int]
    meta: _meta_pb2.Meta
    device_id: str
    district_id: str
    award_id: str
    epoch: int
    version: int
    from_us: int
    to_us: int
    delivered_j: int
    samples: _containers.RepeatedCompositeFieldContainer[EvidenceSample]
    signature: bytes
    def __init__(self, meta: _Optional[_Union[_meta_pb2.Meta, _Mapping[_Any, _Any]]] = ..., device_id: _Optional[str] = ..., district_id: _Optional[str] = ..., award_id: _Optional[str] = ..., epoch: _Optional[int] = ..., version: _Optional[int] = ..., from_us: _Optional[int] = ..., to_us: _Optional[int] = ..., delivered_j: _Optional[int] = ..., samples: _Optional[_Iterable[_Union[EvidenceSample, _Mapping[_Any, _Any]]]] = ..., signature: _Optional[bytes] = ...) -> None: ...

class MeterReading(_message.Message):
    __slots__ = ("meta", "device_id", "meter_id", "from_us", "to_us", "exported_j", "signature")
    META_FIELD_NUMBER: _ClassVar[int]
    DEVICE_ID_FIELD_NUMBER: _ClassVar[int]
    METER_ID_FIELD_NUMBER: _ClassVar[int]
    FROM_US_FIELD_NUMBER: _ClassVar[int]
    TO_US_FIELD_NUMBER: _ClassVar[int]
    EXPORTED_J_FIELD_NUMBER: _ClassVar[int]
    SIGNATURE_FIELD_NUMBER: _ClassVar[int]
    meta: _meta_pb2.Meta
    device_id: str
    meter_id: str
    from_us: int
    to_us: int
    exported_j: int
    signature: bytes
    def __init__(self, meta: _Optional[_Union[_meta_pb2.Meta, _Mapping[_Any, _Any]]] = ..., device_id: _Optional[str] = ..., meter_id: _Optional[str] = ..., from_us: _Optional[int] = ..., to_us: _Optional[int] = ..., exported_j: _Optional[int] = ..., signature: _Optional[bytes] = ...) -> None: ...

class CommandAck(_message.Message):
    __slots__ = ("meta", "device_id", "award_id", "epoch", "version", "outcome")
    META_FIELD_NUMBER: _ClassVar[int]
    DEVICE_ID_FIELD_NUMBER: _ClassVar[int]
    AWARD_ID_FIELD_NUMBER: _ClassVar[int]
    EPOCH_FIELD_NUMBER: _ClassVar[int]
    VERSION_FIELD_NUMBER: _ClassVar[int]
    OUTCOME_FIELD_NUMBER: _ClassVar[int]
    meta: _meta_pb2.Meta
    device_id: str
    award_id: str
    epoch: int
    version: int
    outcome: AckOutcome
    def __init__(self, meta: _Optional[_Union[_meta_pb2.Meta, _Mapping[_Any, _Any]]] = ..., device_id: _Optional[str] = ..., award_id: _Optional[str] = ..., epoch: _Optional[int] = ..., version: _Optional[int] = ..., outcome: _Optional[_Union[AckOutcome, str]] = ...) -> None: ...
