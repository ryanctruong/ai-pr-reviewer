"""Provider-neutral contract for one structured review generation call."""

from typing import Protocol

from pydantic import Field

from ai_pr_reviewer.models import AgentOutput, NonEmptyText, StrictModel, Usage


class ProviderRequest(StrictModel):
    """Trusted instructions and untrusted review input stay in separate fields.

    Adapters must preserve that separation in provider message roles. Separation
    alone does not prevent prompt injection; repository text remains untrusted.
    Credentials belong in adapter configuration, never in this request.
    """

    model: NonEmptyText
    instructions: NonEmptyText
    input_text: NonEmptyText
    max_output_tokens: int = Field(gt=0)
    timeout_seconds: float = Field(gt=0, allow_inf_nan=False)


class ProviderResponse(StrictModel):
    """Only a complete, schema-validated output counts as a successful response.

    A valid empty findings list is a successful review. Refused, truncated, or
    invalid outputs must raise ProviderError instead of becoming empty findings.
    """

    output: AgentOutput
    usage: Usage = Field(default_factory=Usage)


class ProviderError(Exception):
    """An adapter could not produce a complete structured response.

    Adapters should use safe messages without credentials, repository content,
    or raw SDK responses. Usage may include work consumed by a failed call.
    The caller owns retry policy and conversion to an AgentResult.
    """

    def __init__(
        self, message: str, *, retryable: bool = False, usage: Usage | None = None
    ) -> None:
        super().__init__(message)
        self.retryable = retryable
        self.usage = usage if usage is not None else Usage()


class ReviewProvider(Protocol):
    """Synchronous boundary for the local MVP; no Git or filesystem access.

    Implementations enforce the request timeout and output-token limit, validate
    the response as AgentOutput, and translate SDK failures to ProviderError.
    Callers control retries so SDK defaults must not introduce hidden retries.
    """

    def generate(self, request: ProviderRequest) -> ProviderResponse:
        """Generate one structured review or raise ProviderError."""
        ...
