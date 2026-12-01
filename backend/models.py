from dataclasses import dataclass, asdict
from datetime import datetime, timezone
from uuid import uuid4
import re
from typing import Any


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass(frozen=True)
class Brief:
    brand: str
    product: str
    objective: str
    audience: str
    tone: str
    colors: tuple[str, ...]
    platforms: tuple[str, ...]
    duration: int

    def __post_init__(self):
        for name in ('brand', 'product', 'objective', 'audience', 'tone'):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f'Invalid {name}')
        if not isinstance(self.colors, (tuple, list)) or not self.colors or any(not isinstance(c, str) or not re.fullmatch(r'#[0-9a-fA-F]{6}', c) for c in self.colors):
            raise ValueError('Colors must be hex RGB values')
        if not isinstance(self.platforms, (tuple, list)) or not self.platforms or any(not isinstance(p, str) or not p.strip() for p in self.platforms):
            raise ValueError('Platforms required')
        if type(self.duration) is not int or not 1 <= self.duration <= 90:
            raise ValueError('Duration must be 1–90 days')


@dataclass(frozen=True)
class Message:
    campaign_id: str
    task_id: str
    sender: str
    recipient: str
    kind: str
    payload: dict[str, Any]
    message_id: str
    timestamp: str

    def __post_init__(self):
        if not all(isinstance(v, str) and v.strip() for v in (self.campaign_id,self.task_id,self.sender,self.recipient,self.message_id,self.timestamp)):
            raise ValueError('Missing message fields')
        if {self.sender,self.recipient} != {'visual','copy'} or self.kind not in {'concept','feedback'} or not isinstance(self.payload,dict):
            raise ValueError('Invalid message routing/schema')
        if (self.kind == 'concept') != (self.sender == 'visual'):
            raise ValueError('Invalid sender for message kind')
        datetime.fromisoformat(self.timestamp)

    @classmethod
    def create(cls, campaign_id, sender, recipient, kind, payload):
        return cls(campaign_id, 'creative', sender, recipient, kind, payload, str(uuid4()), now())

    def to_dict(self):
        return asdict(self)
