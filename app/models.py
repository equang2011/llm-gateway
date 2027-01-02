from typing import Annotated, Literal

from pydantic import BaseModel, Field, StringConstraints, model_validator


class FunctionCall(BaseModel):
    name: str
    # JSON text written by the model. It can be malformed, so the caller parses it.
    arguments: str


class ToolCall(BaseModel):
    id: str
    type: Literal["function"]
    function: FunctionCall


class Message(BaseModel):
    role: Literal["system", "user", "assistant", "tool"]
    content: str | None = None
    # On an assistant message: the tools the model asked for.
    tool_calls: list[ToolCall] | None = None
    # On a tool message: which of those requests this result answers.
    tool_call_id: str | None = None
    # On an assistant message: the model's reasoning, sent back unchanged.
    reasoning_details: list[dict] | None = None

    @model_validator(mode="after")
    def check_fields_match_role(self):
        if self.content is None and not self.tool_calls:
            raise ValueError("content is required unless the message has tool_calls")
        if self.role == "tool" and not self.tool_call_id:
            raise ValueError("a tool message needs tool_call_id")
        if self.role != "tool" and self.tool_call_id is not None:
            raise ValueError("only tool messages can have tool_call_id")
        if self.role != "assistant" and (self.tool_calls or self.reasoning_details):
            raise ValueError(
                "only assistant messages can have tool_calls or reasoning_details"
            )
        return self


class InvokeRequest(BaseModel):
    model: str
    messages: list[Message]
    # Passed to the provider as is, so the provider checks each tool's schema.
    tools: list[dict] | None = None


class InvokeResponse(BaseModel):
    model: str
    content: str | None  # None when the model only asked for tools
    finish_reason: str
    provider_model: str
    # Left out of the JSON unless set, so chat-only callers see no new fields.
    tool_calls: list[ToolCall] | None = None
    reasoning_details: list[dict] | None = None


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
