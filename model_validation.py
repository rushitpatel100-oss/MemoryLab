"""Validate untrusted local model responses and reject excessive text inputs."""


MAX_TOPIC_CHARS = 512
MAX_FACT_CHARS = 12000
MAX_QUESTION_CHARS = 4000


def chat_content(payload: object) -> str:
    """Return usable message text or a predictable error."""
    if not isinstance(payload, dict) or not isinstance(payload.get("message"), dict):
        raise ValueError("Ollama returned an invalid chat response.")
    content = payload["message"].get("content")
    if not isinstance(content, str) or not content.strip():
        raise ValueError("The local model returned an empty or invalid answer.")
    return content.strip()


def validate_text(value: str, name: str, maximum: int) -> str:
    """Bound request sizes without silently truncating facts or questions."""
    if not isinstance(value, str):
        raise ValueError(f"{name} must be text.")
    if len(value) > maximum:
        raise ValueError(f"{name} exceeds the {maximum}-character limit.")
    return value
