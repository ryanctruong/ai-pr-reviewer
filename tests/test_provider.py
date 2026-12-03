import pytest
from pydantic import ValidationError

from ai_pr_reviewer.models import AgentOutput, Usage
from ai_pr_reviewer.provider import (
    ProviderError, ProviderRequest, ProviderResponse, ReviewProvider,
)


def request(**overrides):
    return ProviderRequest(**{
        "model": "test-model", "instructions": "Review Python changes.",
        "input_text": "Untrusted diff content", "max_output_tokens": 1000,
        "timeout_seconds": 30.0, **overrides,
    })


@pytest.mark.parametrize("overrides", [
    {"model": " "}, {"instructions": ""}, {"input_text": " "},
    {"max_output_tokens": 0}, {"max_output_tokens": True},
    {"max_output_tokens": "1000"}, {"timeout_seconds": 0.0},
    {"timeout_seconds": float("inf")}, {"timeout_seconds": float("nan")},
    {"api_key": "not-allowed"},
])
def test_invalid_request(overrides):
    with pytest.raises(ValidationError):
        request(**overrides)


def test_fake_provider_can_return_valid_empty_review_without_inheritance():
    class FakeProvider:
        def generate(self, value: ProviderRequest) -> ProviderResponse:
            assert value.instructions == "Review Python changes."
            assert value.input_text == "Untrusted diff content"
            return ProviderResponse(
                output=AgentOutput(findings=[]),
                usage=Usage(input_tokens=20, output_tokens=5, llm_calls=1),
            )

    provider: ReviewProvider = FakeProvider()
    response = provider.generate(request())
    assert response.output.findings == []
    assert response.usage.llm_calls == 1
    assert response.usage.input_tokens == 20


@pytest.mark.parametrize("output", [{}, {"findings": [{}]}, {"findings": [], "status": "completed"}])
def test_malformed_output_cannot_be_a_successful_response(output):
    with pytest.raises(ValidationError):
        ProviderResponse(output=output)


def test_provider_failure_is_distinct_from_empty_success():
    class FailingProvider:
        def generate(self, value: ProviderRequest) -> ProviderResponse:
            raise ProviderError(
                "Provider request timed out", retryable=True,
                usage=Usage(llm_calls=1),
            )

    provider: ReviewProvider = FailingProvider()
    with pytest.raises(ProviderError) as caught:
        provider.generate(request())
    assert caught.value.retryable is True
    assert caught.value.usage.llm_calls == 1
    assert str(caught.value) == "Provider request timed out"


def test_error_defaults_do_not_share_usage():
    first, second = ProviderError("Invalid output"), ProviderError("Refused output")
    first.usage.llm_calls = 1
    assert second.usage.llm_calls == 0
    assert second.retryable is False
