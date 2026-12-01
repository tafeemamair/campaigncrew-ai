from typing import Protocol, Any
from .models import Brief, Message


class AgentExecutionProvider(Protocol):
    def execute(self, agent: str, brief: Brief, context: dict[str, Any]) -> dict[str, Any]: ...


class CommunicationProvider(Protocol):
    def send(self, message: Message) -> None: ...
    def receive(self, campaign_id: str, recipient: str) -> Message: ...


class SkillProvider(Protocol):
    def invoke(self, skill: str, inputs: dict[str, Any]) -> dict[str, Any]: ...


class RenderingProvider(Protocol):
    def render(self, concept: dict[str, Any], copy: dict[str, Any]) -> bytes: ...


class StorageProvider(Protocol):
    def save(self, campaign_id: str, campaign: dict[str, Any]) -> None: ...


class DeliverableAutomationProvider(Protocol):
    def package(self, campaign: dict[str, Any]) -> bytes: ...


class LocalTestCommunication:
    """In-memory deterministic transport; NOT BAND."""
    mode = 'local_fixture'
    def __init__(self):
        self.pending: list[Message] = []
        self.logs: list[Message] = []

    def send(self, message: Message) -> None:
        self.pending.append(message)
        self.logs.append(message)

    def receive(self, campaign_id: str, recipient: str) -> Message:
        for i, message in enumerate(self.pending):
            if message.campaign_id == campaign_id and message.recipient == recipient:
                return self.pending.pop(i)
        raise LookupError('No matching message')
