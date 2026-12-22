from ballast.common.v1 import meta_pb2 as _meta_pb2
from google.protobuf.internal import enum_type_wrapper as _enum_type_wrapper
from google.protobuf import descriptor as _descriptor
from google.protobuf import message as _message
from collections.abc import Mapping as _Mapping
from typing import Any as _Any, ClassVar as _ClassVar, Optional as _Optional, Union as _Union

DESCRIPTOR: _descriptor.FileDescriptor

class CommandKind(int, metaclass=_enum_type_wrapper.EnumTypeWrapper):
    __slots__ = ()
    COMMAND_KIND_UNSPECIFIED: _ClassVar[CommandKind]
    COMMAND_KIND_ARM: _ClassVar[CommandKind]
    COMMAND_KIND_RELEASE: _ClassVar[CommandKind]

class DeliveryVerdict(int, metaclass=_enum_type_wrapper.EnumTypeWrapper):
    __slots__ = ()
    DELIVERY_VERDICT_UNSPECIFIED: _ClassVar[DeliveryVerdict]
    DELIVERY_VERDICT_DELIVERED: _ClassVar[DeliveryVerdict]
    DELIVERY_VERDICT_SHORT: _ClassVar[DeliveryVerdict]
    DELIVERY_VERDICT_ABSENT: _ClassVar[DeliveryVerdict]
    DELIVERY_VERDICT_DISPUTED: _ClassVar[DeliveryVerdict]
COMMAND_KIND_UNSPECIFIED: CommandKind
COMMAND_KIND_ARM: CommandKind
COMMAND_KIND_RELEASE: CommandKind
DELIVERY_VERDICT_UNSPECIFIED: DeliveryVerdict
DELIVERY_VERDICT_DELIVERED: DeliveryVerdict
DELIVERY_VERDICT_SHORT: DeliveryVerdict
DELIVERY_VERDICT_ABSENT: DeliveryVerdict
DELIVERY_VERDICT_DISPUTED: DeliveryVerdict

class DroopCurve(_message.Message):
    __slots__ = ("nominal_uhz", "deadband_uhz", "full_at_uhz", "power_limit_w")
    NOMINAL_UHZ_FIELD_NUMBER: _ClassVar[int]
    DEADBAND_UHZ_FIELD_NUMBER: _ClassVar[int]
    FULL_AT_UHZ_FIELD_NUMBER: _ClassVar[int]
    POWER_LIMIT_W_FIELD_NUMBER: _ClassVar[int]
    nominal_uhz: int
    deadband_uhz: int
    full_at_uhz: int
    power_limit_w: int
    def __init__(self, nominal_uhz: _Optional[int] = ..., deadband_uhz: _Optional[int] = ..., full_at_uhz: _Optional[int] = ..., power_limit_w: _Optional[int] = ...) -> None: ...

class Command(_message.Message):
    __slots__ = ("meta", "device_id", "award_id", "kind", "epoch", "version", "valid_from_us", "until_us", "curve", "signature")
    META_FIELD_NUMBER: _ClassVar[int]
    DEVICE_ID_FIELD_NUMBER: _ClassVar[int]
    AWARD_ID_FIELD_NUMBER: _ClassVar[int]
    KIND_FIELD_NUMBER: _ClassVar[int]
    EPOCH_FIELD_NUMBER: _ClassVar[int]
    VERSION_FIELD_NUMBER: _ClassVar[int]
    VALID_FROM_US_FIELD_NUMBER: _ClassVar[int]
    UNTIL_US_FIELD_NUMBER: _ClassVar[int]
    CURVE_FIELD_NUMBER: _ClassVar[int]
    SIGNATURE_FIELD_NUMBER: _ClassVar[int]
    meta: _meta_pb2.Meta
    device_id: str
    award_id: str
    kind: CommandKind
    epoch: int
    version: int
    valid_from_us: int
    until_us: int
    curve: DroopCurve
    signature: bytes
    def __init__(self, meta: _Optional[_Union[_meta_pb2.Meta, _Mapping[_Any, _Any]]] = ..., device_id: _Optional[str] = ..., award_id: _Optional[str] = ..., kind: _Optional[_Union[CommandKind, str]] = ..., epoch: _Optional[int] = ..., version: _Optional[int] = ..., valid_from_us: _Optional[int] = ..., until_us: _Optional[int] = ..., curve: _Optional[_Union[DroopCurve, _Mapping[_Any, _Any]]] = ..., signature: _Optional[bytes] = ...) -> None: ...

class DeliveryVerified(_message.Message):
    __slots__ = ("meta", "event_id", "award_id", "device_id", "district_id", "from_us", "to_us", "owed_j", "evidence_j", "metered_j", "accepted_j", "verdict")
    META_FIELD_NUMBER: _ClassVar[int]
    EVENT_ID_FIELD_NUMBER: _ClassVar[int]
    AWARD_ID_FIELD_NUMBER: _ClassVar[int]
    DEVICE_ID_FIELD_NUMBER: _ClassVar[int]
    DISTRICT_ID_FIELD_NUMBER: _ClassVar[int]
    FROM_US_FIELD_NUMBER: _ClassVar[int]
    TO_US_FIELD_NUMBER: _ClassVar[int]
    OWED_J_FIELD_NUMBER: _ClassVar[int]
    EVIDENCE_J_FIELD_NUMBER: _ClassVar[int]
    METERED_J_FIELD_NUMBER: _ClassVar[int]
    ACCEPTED_J_FIELD_NUMBER: _ClassVar[int]
    VERDICT_FIELD_NUMBER: _ClassVar[int]
    meta: _meta_pb2.Meta
    event_id: str
    award_id: str
    device_id: str
    district_id: str
    from_us: int
    to_us: int
    owed_j: int
    evidence_j: int
    metered_j: int
    accepted_j: int
    verdict: DeliveryVerdict
    def __init__(self, meta: _Optional[_Union[_meta_pb2.Meta, _Mapping[_Any, _Any]]] = ..., event_id: _Optional[str] = ..., award_id: _Optional[str] = ..., device_id: _Optional[str] = ..., district_id: _Optional[str] = ..., from_us: _Optional[int] = ..., to_us: _Optional[int] = ..., owed_j: _Optional[int] = ..., evidence_j: _Optional[int] = ..., metered_j: _Optional[int] = ..., accepted_j: _Optional[int] = ..., verdict: _Optional[_Union[DeliveryVerdict, str]] = ...) -> None: ...

class DeliveryManifest(_message.Message):
    __slots__ = ("meta", "event_id", "award_id", "deliveries", "accepted_j", "deliveries_sha256")
    META_FIELD_NUMBER: _ClassVar[int]
    EVENT_ID_FIELD_NUMBER: _ClassVar[int]
    AWARD_ID_FIELD_NUMBER: _ClassVar[int]
    DELIVERIES_FIELD_NUMBER: _ClassVar[int]
    ACCEPTED_J_FIELD_NUMBER: _ClassVar[int]
    DELIVERIES_SHA256_FIELD_NUMBER: _ClassVar[int]
    meta: _meta_pb2.Meta
    event_id: str
    award_id: str
    deliveries: int
    accepted_j: int
    deliveries_sha256: str
    def __init__(self, meta: _Optional[_Union[_meta_pb2.Meta, _Mapping[_Any, _Any]]] = ..., event_id: _Optional[str] = ..., award_id: _Optional[str] = ..., deliveries: _Optional[int] = ..., accepted_j: _Optional[int] = ..., deliveries_sha256: _Optional[str] = ...) -> None: ...
