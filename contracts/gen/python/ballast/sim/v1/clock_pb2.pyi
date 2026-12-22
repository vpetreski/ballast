import datetime

from ballast.common.v1 import meta_pb2 as _meta_pb2
from google.protobuf import timestamp_pb2 as _timestamp_pb2
from google.protobuf import descriptor as _descriptor
from google.protobuf import message as _message
from collections.abc import Mapping as _Mapping
from typing import Any as _Any, ClassVar as _ClassVar, Optional as _Optional, Union as _Union

DESCRIPTOR: _descriptor.FileDescriptor

class ClockAnchor(_message.Message):
    __slots__ = ("meta", "anchor_wall", "anchor_scenario_us", "speed_milli", "revision")
    META_FIELD_NUMBER: _ClassVar[int]
    ANCHOR_WALL_FIELD_NUMBER: _ClassVar[int]
    ANCHOR_SCENARIO_US_FIELD_NUMBER: _ClassVar[int]
    SPEED_MILLI_FIELD_NUMBER: _ClassVar[int]
    REVISION_FIELD_NUMBER: _ClassVar[int]
    meta: _meta_pb2.Meta
    anchor_wall: _timestamp_pb2.Timestamp
    anchor_scenario_us: int
    speed_milli: int
    revision: int
    def __init__(self, meta: _Optional[_Union[_meta_pb2.Meta, _Mapping[_Any, _Any]]] = ..., anchor_wall: _Optional[_Union[datetime.datetime, _timestamp_pb2.Timestamp, _Mapping[_Any, _Any]]] = ..., anchor_scenario_us: _Optional[int] = ..., speed_milli: _Optional[int] = ..., revision: _Optional[int] = ...) -> None: ...
