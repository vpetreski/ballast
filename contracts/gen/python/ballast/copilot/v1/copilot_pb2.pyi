from ballast.common.v1 import meta_pb2 as _meta_pb2
from google.protobuf.internal import containers as _containers
from google.protobuf.internal import enum_type_wrapper as _enum_type_wrapper
from google.protobuf import descriptor as _descriptor
from google.protobuf import message as _message
from collections.abc import Iterable as _Iterable, Mapping as _Mapping
from typing import Any as _Any, ClassVar as _ClassVar, Optional as _Optional, Union as _Union

DESCRIPTOR: _descriptor.FileDescriptor

class DecisionOutcome(int, metaclass=_enum_type_wrapper.EnumTypeWrapper):
    __slots__ = ()
    DECISION_OUTCOME_UNSPECIFIED: _ClassVar[DecisionOutcome]
    DECISION_OUTCOME_APPROVED: _ClassVar[DecisionOutcome]
    DECISION_OUTCOME_REJECTED: _ClassVar[DecisionOutcome]
DECISION_OUTCOME_UNSPECIFIED: DecisionOutcome
DECISION_OUTCOME_APPROVED: DecisionOutcome
DECISION_OUTCOME_REJECTED: DecisionOutcome

class Citation(_message.Message):
    __slots__ = ("query_id", "result_sha256")
    QUERY_ID_FIELD_NUMBER: _ClassVar[int]
    RESULT_SHA256_FIELD_NUMBER: _ClassVar[int]
    query_id: str
    result_sha256: str
    def __init__(self, query_id: _Optional[str] = ..., result_sha256: _Optional[str] = ...) -> None: ...

class Claim(_message.Message):
    __slots__ = ("text", "citations")
    TEXT_FIELD_NUMBER: _ClassVar[int]
    CITATIONS_FIELD_NUMBER: _ClassVar[int]
    text: str
    citations: _containers.RepeatedCompositeFieldContainer[Citation]
    def __init__(self, text: _Optional[str] = ..., citations: _Optional[_Iterable[_Union[Citation, _Mapping[_Any, _Any]]]] = ...) -> None: ...

class Proposal(_message.Message):
    __slots__ = ("meta", "proposal_id", "event_id", "findings", "change", "rationale")
    META_FIELD_NUMBER: _ClassVar[int]
    PROPOSAL_ID_FIELD_NUMBER: _ClassVar[int]
    EVENT_ID_FIELD_NUMBER: _ClassVar[int]
    FINDINGS_FIELD_NUMBER: _ClassVar[int]
    CHANGE_FIELD_NUMBER: _ClassVar[int]
    RATIONALE_FIELD_NUMBER: _ClassVar[int]
    meta: _meta_pb2.Meta
    proposal_id: str
    event_id: str
    findings: _containers.RepeatedCompositeFieldContainer[Claim]
    change: ParameterChange
    rationale: Claim
    def __init__(self, meta: _Optional[_Union[_meta_pb2.Meta, _Mapping[_Any, _Any]]] = ..., proposal_id: _Optional[str] = ..., event_id: _Optional[str] = ..., findings: _Optional[_Iterable[_Union[Claim, _Mapping[_Any, _Any]]]] = ..., change: _Optional[_Union[ParameterChange, _Mapping[_Any, _Any]]] = ..., rationale: _Optional[_Union[Claim, _Mapping[_Any, _Any]]] = ...) -> None: ...

class ParameterChange(_message.Message):
    __slots__ = ("deadband_uhz", "full_at_uhz")
    DEADBAND_UHZ_FIELD_NUMBER: _ClassVar[int]
    FULL_AT_UHZ_FIELD_NUMBER: _ClassVar[int]
    deadband_uhz: int
    full_at_uhz: int
    def __init__(self, deadband_uhz: _Optional[int] = ..., full_at_uhz: _Optional[int] = ...) -> None: ...

class OperatorDecision(_message.Message):
    __slots__ = ("meta", "proposal_id", "outcome", "operator_id", "reason", "change")
    META_FIELD_NUMBER: _ClassVar[int]
    PROPOSAL_ID_FIELD_NUMBER: _ClassVar[int]
    OUTCOME_FIELD_NUMBER: _ClassVar[int]
    OPERATOR_ID_FIELD_NUMBER: _ClassVar[int]
    REASON_FIELD_NUMBER: _ClassVar[int]
    CHANGE_FIELD_NUMBER: _ClassVar[int]
    meta: _meta_pb2.Meta
    proposal_id: str
    outcome: DecisionOutcome
    operator_id: str
    reason: str
    change: ParameterChange
    def __init__(self, meta: _Optional[_Union[_meta_pb2.Meta, _Mapping[_Any, _Any]]] = ..., proposal_id: _Optional[str] = ..., outcome: _Optional[_Union[DecisionOutcome, str]] = ..., operator_id: _Optional[str] = ..., reason: _Optional[str] = ..., change: _Optional[_Union[ParameterChange, _Mapping[_Any, _Any]]] = ...) -> None: ...
