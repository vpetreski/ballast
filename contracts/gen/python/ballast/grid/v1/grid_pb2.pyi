from ballast.common.v1 import meta_pb2 as _meta_pb2
from google.protobuf.internal import enum_type_wrapper as _enum_type_wrapper
from google.protobuf import descriptor as _descriptor
from google.protobuf import message as _message
from collections.abc import Mapping as _Mapping
from typing import Any as _Any, ClassVar as _ClassVar, Optional as _Optional, Union as _Union

DESCRIPTOR: _descriptor.FileDescriptor

class GridEventKind(int, metaclass=_enum_type_wrapper.EnumTypeWrapper):
    __slots__ = ()
    GRID_EVENT_KIND_UNSPECIFIED: _ClassVar[GridEventKind]
    GRID_EVENT_KIND_UNDERFREQUENCY: _ClassVar[GridEventKind]

class GridEventPhase(int, metaclass=_enum_type_wrapper.EnumTypeWrapper):
    __slots__ = ()
    GRID_EVENT_PHASE_UNSPECIFIED: _ClassVar[GridEventPhase]
    GRID_EVENT_PHASE_OPENED: _ClassVar[GridEventPhase]
    GRID_EVENT_PHASE_CLOSED: _ClassVar[GridEventPhase]
GRID_EVENT_KIND_UNSPECIFIED: GridEventKind
GRID_EVENT_KIND_UNDERFREQUENCY: GridEventKind
GRID_EVENT_PHASE_UNSPECIFIED: GridEventPhase
GRID_EVENT_PHASE_OPENED: GridEventPhase
GRID_EVENT_PHASE_CLOSED: GridEventPhase

class GridEvent(_message.Message):
    __slots__ = ("meta", "event_id", "kind", "phase", "opened_at_us", "closed_at_us", "nadir_uhz", "nadir_at_us", "rocof_uhz_per_s")
    META_FIELD_NUMBER: _ClassVar[int]
    EVENT_ID_FIELD_NUMBER: _ClassVar[int]
    KIND_FIELD_NUMBER: _ClassVar[int]
    PHASE_FIELD_NUMBER: _ClassVar[int]
    OPENED_AT_US_FIELD_NUMBER: _ClassVar[int]
    CLOSED_AT_US_FIELD_NUMBER: _ClassVar[int]
    NADIR_UHZ_FIELD_NUMBER: _ClassVar[int]
    NADIR_AT_US_FIELD_NUMBER: _ClassVar[int]
    ROCOF_UHZ_PER_S_FIELD_NUMBER: _ClassVar[int]
    meta: _meta_pb2.Meta
    event_id: str
    kind: GridEventKind
    phase: GridEventPhase
    opened_at_us: int
    closed_at_us: int
    nadir_uhz: int
    nadir_at_us: int
    rocof_uhz_per_s: int
    def __init__(self, meta: _Optional[_Union[_meta_pb2.Meta, _Mapping[_Any, _Any]]] = ..., event_id: _Optional[str] = ..., kind: _Optional[_Union[GridEventKind, str]] = ..., phase: _Optional[_Union[GridEventPhase, str]] = ..., opened_at_us: _Optional[int] = ..., closed_at_us: _Optional[int] = ..., nadir_uhz: _Optional[int] = ..., nadir_at_us: _Optional[int] = ..., rocof_uhz_per_s: _Optional[int] = ...) -> None: ...
