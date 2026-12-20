import pytest

from archbrief.safety import looks_secret, redact


@pytest.mark.parametrize(
    "value",
    [
        "sk-ant-api03-abcdefghijklmnop",
        "ghp_abcdefghijklmnopqrstuvwxyz0123456789",
        "AKIAIOSFODNN7EXAMPLE",
        "xoxb-1234567890-abcdefghij",
        "aB3dE5gH7jK9mN1pQ3rS5tU7vW9",
    ],
)
def test_secret_like_tokens_are_redacted(value):
    assert looks_secret(value)
    assert redact(f"/hook/{value}") == "/hook/[redacted]"


@pytest.mark.parametrize(
    "value",
    [
        "DATABASE_URL",
        "/api/users/{user_id}/avatar",
        "package.module.function_name",
        "a perfectly normal sentence",
    ],
)
def test_ordinary_text_is_kept(value):
    assert redact(value) == value


def test_credentials_in_urls_are_redacted():
    assert redact("postgres://admin:hunter2@db:5432/app") == "postgres://[redacted]@db:5432/app"


def test_pem_block_is_redacted():
    assert redact("-----BEGIN RSA PRIVATE KEY-----\nabc") == "[redacted]"
