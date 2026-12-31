"""Claude. API reference: https://platform.claude.com/docs/en/api/messages/create

Import this module only when it is needed: the SDK takes several seconds to load.
"""

import logging

import anthropic
import httpx2

from app.modules.ai_gateway.contracts import (
    LLMRequest,
    LLMResponse,
    ProviderInvalidOutputError,
    ProviderRateLimitedError,
    ProviderRequestRejectedError,
    ProviderTimeoutError,
    ProviderUnavailableError,
    StopReason,
    Usage,
)
from app.modules.ai_gateway.providers.retry import with_one_retry

logger = logging.getLogger(__name__)

TIMEOUT_SECONDS = 25
# How much the model thinks before it answers. Thinking is billed as output.
EFFORT = "medium"

# Whatever is not listed here, also a value that is new to us, counts as "invalid".
STOP_REASONS: dict[str, StopReason] = {
    "end_turn": "complete",
    "max_tokens": "truncated",
    "model_context_window_exceeded": "truncated",
    "refusal": "refused",
}


class AnthropicLLM:
    name = "anthropic"
    model = "claude-opus-5-6"

    def __init__(self, api_key: str, http_client: httpx2.Client | None = None) -> None:
        self._client = anthropic.Anthropic(
            api_key=api_key,
            # Fixed, or the SDK takes it from an environment variable that we do not control.
            base_url="https://api.anthropic.com",
            timeout=TIMEOUT_SECONDS,
            # The SDK would also retry after a timeout, and sleep for as long as the server's
            # "retry-after" says, without a limit. We use with_one_retry instead, never both:
            # the number of calls would multiply, and so would the bill.
            max_retries=0,
            http_client=http_client,
        )

    def generate(self, request: LLMRequest) -> LLMResponse:
        output_config: dict[str, object] = {"effort": EFFORT}
        if request.output_schema:
            schema = anthropic.transform_schema(request.output_schema)
            output_config["format"] = {"type": "json_schema", "schema": schema}
        body = {
            "model": self.model,
            "max_tokens": request.max_output_tokens,
            "system": request.system,
            "messages": [{"role": item.role, "content": item.content} for item in request.messages],
            "output_config": output_config,
        }
        return _read(with_one_retry(lambda: self._create(body)))

    def _create(self, body: dict[str, object]) -> anthropic.types.Message:
        try:
            return self._client.messages.create(**body)
        except (anthropic.APITimeoutError, anthropic.GatewayTimeoutError):
            raise ProviderTimeoutError from None
        except anthropic.APIConnectionError:
            raise ProviderUnavailableError from None
        except anthropic.APIStatusError as error:
            raise _translate(error) from None


def _translate(error: anthropic.APIStatusError) -> Exception:
    # Not the message: it may repeat what we sent.
    fields = {
        "status": error.status_code,
        "type": error.type,
        "error_code": error.error_code,
        "provider_request_id": error.request_id,
    }
    logger.warning("Anthropic refused", extra={"fields": fields})
    if error.status_code == 429:
        return ProviderRateLimitedError()
    if error.status_code >= 500:
        return ProviderUnavailableError()
    return ProviderRequestRejectedError()


def _read(message: anthropic.types.Message) -> LLMResponse:
    # The SDK does not check answers, so a proxy's error page with status 200 gets this far.
    try:
        return LLMResponse(
            text="".join(block.text for block in message.content if block.type == "text"),
            stop_reason=STOP_REASONS.get(message.stop_reason, "invalid"),
            usage=Usage(
                input_tokens=message.usage.input_tokens,
                output_tokens=message.usage.output_tokens,
                cache_read_tokens=message.usage.cache_read_input_tokens or 0,
            ),
        )
    except (AttributeError, TypeError):
        raise ProviderInvalidOutputError from None
