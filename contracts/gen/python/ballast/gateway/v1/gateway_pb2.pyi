from ballast.device.v1 import device_pb2 as _device_pb2
from ballast.dispatch.v1 import dispatch_pb2 as _dispatch_pb2
from google.protobuf.internal import containers as _containers
from google.protobuf import descriptor as _descriptor
from google.protobuf import message as _message
from collections.abc import Iterable as _Iterable, Mapping as _Mapping
from typing import Any as _Any, ClassVar as _ClassVar, Optional as _Optional, Union as _Union

DESCRIPTOR: _descriptor.FileDescriptor

class ConnectRequest(_message.Message):
    __slots__ = ("hello", "reading", "state", "evidence", "meter", "ack")
    HELLO_FIELD_NUMBER: _ClassVar[int]
    READING_FIELD_NUMBER: _ClassVar[int]
    STATE_FIELD_NUMBER: _ClassVar[int]
    EVIDENCE_FIELD_NUMBER: _ClassVar[int]
    METER_FIELD_NUMBER: _ClassVar[int]
    ACK_FIELD_NUMBER: _ClassVar[int]
    hello: Hello
    reading: _device_pb2.Reading
    state: _device_pb2.DeviceState
    evidence: _device_pb2.Evidence
    meter: _device_pb2.MeterReading
    ack: _device_pb2.CommandAck
    def __init__(self, hello: _Optional[_Union[Hello, _Mapping[_Any, _Any]]] = ..., reading: _Optional[_Union[_device_pb2.Reading, _Mapping[_Any, _Any]]] = ..., state: _Optional[_Union[_device_pb2.DeviceState, _Mapping[_Any, _Any]]] = ..., evidence: _Optional[_Union[_device_pb2.Evidence, _Mapping[_Any, _Any]]] = ..., meter: _Optional[_Union[_device_pb2.MeterReading, _Mapping[_Any, _Any]]] = ..., ack: _Optional[_Union[_device_pb2.CommandAck, _Mapping[_Any, _Any]]] = ...) -> None: ...

class Hello(_message.Message):
    __slots__ = ("concentrator_id", "device_ids")
    CONCENTRATOR_ID_FIELD_NUMBER: _ClassVar[int]
    DEVICE_IDS_FIELD_NUMBER: _ClassVar[int]
    concentrator_id: str
    device_ids: _containers.RepeatedScalarFieldContainer[str]
    def __init__(self, concentrator_id: _Optional[str] = ..., device_ids: _Optional[_Iterable[str]] = ...) -> None: ...

class ConnectResponse(_message.Message):
    __slots__ = ("command", "durable", "slow_down")
    COMMAND_FIELD_NUMBER: _ClassVar[int]
    DURABLE_FIELD_NUMBER: _ClassVar[int]
    SLOW_DOWN_FIELD_NUMBER: _ClassVar[int]
    command: _dispatch_pb2.Command
    durable: Durable
    slow_down: SlowDown
    def __init__(self, command: _Optional[_Union[_dispatch_pb2.Command, _Mapping[_Any, _Any]]] = ..., durable: _Optional[_Union[Durable, _Mapping[_Any, _Any]]] = ..., slow_down: _Optional[_Union[SlowDown, _Mapping[_Any, _Any]]] = ...) -> None: ...

class Durable(_message.Message):
    __slots__ = ("message_ids",)
    MESSAGE_IDS_FIELD_NUMBER: _ClassVar[int]
    message_ids: _containers.RepeatedScalarFieldContainer[str]
    def __init__(self, message_ids: _Optional[_Iterable[str]] = ...) -> None: ...

class SlowDown(_message.Message):
    __slots__ = ("min_interval_ms",)
    MIN_INTERVAL_MS_FIELD_NUMBER: _ClassVar[int]
    min_interval_ms: int
    def __init__(self, min_interval_ms: _Optional[int] = ...) -> None: ...
