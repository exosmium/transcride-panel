"""Model catalog value objects.

A :class:`ModelInfo` is what the UI picker needs to know about one model: its
identity, display strings, device, supported languages and whether it is
usable *right now* (weights present, deps importable). The full catalog plus
the default id live in :class:`ModelCatalog`.

These are pure value objects — no I/O — so building the catalog is a separate,
testable step performed by the engine layer (which knows how to probe
availability).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping


@dataclass(frozen=True)
class ModelInfo:
    id: str
    label: str
    tagline: str
    device: str
    backend: str
    languages: tuple[str, ...]
    available: bool
    available_reason: str | None = None
    params: Mapping[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "label": self.label,
            "tagline": self.tagline,
            "device": self.device,
            "backend": self.backend,
            "languages": list(self.languages),
            "available": self.available,
            "available_reason": self.available_reason,
            "params": dict(self.params),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "ModelInfo":
        return cls(
            id=data["id"],
            label=data.get("label", data["id"]),
            tagline=data.get("tagline", ""),
            device=data.get("device", ""),
            backend=data.get("backend", ""),
            languages=tuple(data.get("languages", ())),
            available=bool(data.get("available", False)),
            available_reason=data.get("available_reason"),
            params=dict(data.get("params", {})),
        )


@dataclass(frozen=True)
class ModelCatalog:
    models: tuple[ModelInfo, ...]
    default: str

    def get(self, model_id: str) -> ModelInfo:
        for model in self.models:
            if model.id == model_id:
                return model
        raise KeyError(model_id)

    def first_available(self) -> ModelInfo | None:
        for model in self.models:
            if model.available:
                return model
        return None

    def to_dict(self) -> dict[str, Any]:
        return {"models": [m.to_dict() for m in self.models], "default": self.default}
