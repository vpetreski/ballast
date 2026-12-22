from ballast.common.v1 import meta_pb2 as _meta_pb2
from google.protobuf.internal import enum_type_wrapper as _enum_type_wrapper
from google.protobuf import descriptor as _descriptor
from google.protobuf import message as _message
from collections.abc import Mapping as _Mapping
from typing import Any as _Any, ClassVar as _ClassVar, Optional as _Optional, Union as _Union

DESCRIPTOR: _descriptor.FileDescriptor

class PostingKind(int, metaclass=_enum_type_wrapper.EnumTypeWrapper):
    __slots__ = ()
    POSTING_KIND_UNSPECIFIED: _ClassVar[PostingKind]
    POSTING_KIND_AVAILABILITY: _ClassVar[PostingKind]
    POSTING_KIND_UTILISATION: _ClassVar[PostingKind]
    POSTING_KIND_PENALTY: _ClassVar[PostingKind]
    POSTING_KIND_FEE: _ClassVar[PostingKind]
    POSTING_KIND_REVERSAL: _ClassVar[PostingKind]
POSTING_KIND_UNSPECIFIED: PostingKind
POSTING_KIND_AVAILABILITY: PostingKind
POSTING_KIND_UTILISATION: PostingKind
POSTING_KIND_PENALTY: PostingKind
POSTING_KIND_FEE: PostingKind
POSTING_KIND_REVERSAL: PostingKind

class Posting(_message.Message):
    __slots__ = ("meta", "posting_id", "entry_id", "account_id", "kind", "amount_micros", "currency", "award_id", "event_id", "reverses_entry_id")
    META_FIELD_NUMBER: _ClassVar[int]
    POSTING_ID_FIELD_NUMBER: _ClassVar[int]
    ENTRY_ID_FIELD_NUMBER: _ClassVar[int]
    ACCOUNT_ID_FIELD_NUMBER: _ClassVar[int]
    KIND_FIELD_NUMBER: _ClassVar[int]
    AMOUNT_MICROS_FIELD_NUMBER: _ClassVar[int]
    CURRENCY_FIELD_NUMBER: _ClassVar[int]
    AWARD_ID_FIELD_NUMBER: _ClassVar[int]
    EVENT_ID_FIELD_NUMBER: _ClassVar[int]
    REVERSES_ENTRY_ID_FIELD_NUMBER: _ClassVar[int]
    meta: _meta_pb2.Meta
    posting_id: str
    entry_id: str
    account_id: str
    kind: PostingKind
    amount_micros: int
    currency: str
    award_id: str
    event_id: str
    reverses_entry_id: str
    def __init__(self, meta: _Optional[_Union[_meta_pb2.Meta, _Mapping[_Any, _Any]]] = ..., posting_id: _Optional[str] = ..., entry_id: _Optional[str] = ..., account_id: _Optional[str] = ..., kind: _Optional[_Union[PostingKind, str]] = ..., amount_micros: _Optional[int] = ..., currency: _Optional[str] = ..., award_id: _Optional[str] = ..., event_id: _Optional[str] = ..., reverses_entry_id: _Optional[str] = ...) -> None: ...
