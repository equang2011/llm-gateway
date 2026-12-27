from typing import Annotated, Literal

from pydantic import BaseModel, Field, StringConstraints


class Message(BaseModel):
    role: Literal["system", "user", "assistant"]
    content: str


class InvokeRequest(BaseModel):
    model: str
    messages: list[Message]


class InvokeResponse(BaseModel):
    model: str
    content: str
    finish_reason: str
    provider_model: str


class EmbeddingsRequest(BaseModel):
    model: str
    # 2048 is OpenAI's own limit on inputs per call.
    input: list[Annotated[str, StringConstraints(min_length=1)]] = Field(
        min_length=1,
        max_length=2048,
    )


class EmbeddingItem(BaseModel):
    index: int
    embedding: list[float] = Field(min_length=1)


class EmbeddingsResponse(BaseModel):
    model: str
    data: list[EmbeddingItem]
    provider_model: str


class ModelInfo(BaseModel):
    alias: str
    provider_model: str


class ModelsResponse(BaseModel):
    models: list[ModelInfo]
