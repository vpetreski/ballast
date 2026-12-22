import datetime

from google.protobuf import timestamp_pb2 as _timestamp_pb2
from google.protobuf import descriptor as _descriptor
from google.protobuf import message as _message
from collections.abc import Mapping as _Mapping
from typing import Any as _Any, ClassVar as _ClassVar, Optional as _Optional, Union as _Union

DESCRIPTOR: _descriptor.FileDescriptor

class Meta(_message.Message):
    __slots__ = ("message_id", "event_time_us", "produced_at", "producer")
    MESSAGE_ID_FIELD_NUMBER: _ClassVar[int]
    EVENT_TIME_US_FIELD_NUMBER: _ClassVar[int]
    PRODUCED_AT_FIELD_NUMBER: _ClassVar[int]
    PRODUCER_FIELD_NUMBER: _ClassVar[int]
    message_id: str
    event_time_us: int
    produced_at: _timestamp_pb2.Timestamp
    producer: str
    def __init__(self, message_id: _Optional[str] = ..., event_time_us: _Optional[int] = ..., produced_at: _Optional[_Union[datetime.datetime, _timestamp_pb2.Timestamp, _Mapping[_Any, _Any]]] = ..., producer: _Optional[str] = ...) -> None: ...

class Signed(_message.Message):
    __slots__ = ("meta", "device_id", "key_id", "payload", "signature")
    META_FIELD_NUMBER: _ClassVar[int]
    DEVICE_ID_FIELD_NUMBER: _ClassVar[int]
    KEY_ID_FIELD_NUMBER: _ClassVar[int]
    PAYLOAD_FIELD_NUMBER: _ClassVar[int]
    SIGNATURE_FIELD_NUMBER: _ClassVar[int]
    meta: Meta
    device_id: str
    key_id: str
    payload: bytes
    signature: bytes
    def __init__(self, meta: _Optional[_Union[Meta, _Mapping[_Any, _Any]]] = ..., device_id: _Optional[str] = ..., key_id: _Optional[str] = ..., payload: _Optional[bytes] = ..., signature: _Optional[bytes] = ...) -> None: ...
