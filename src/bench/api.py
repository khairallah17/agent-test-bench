"""Creates the real Anthropic client."""

import anthropic
from dotenv import load_dotenv

# The SDK waits and retries by itself on rate limits, server errors and lost connections. Its
# default of 2 retries is low for many conversations at once.
MAX_RETRIES = 6


# A rejected key or an unknown model would make every other call fail in the same way.
FATAL_ERRORS = (
    anthropic.AuthenticationError,
    anthropic.PermissionDeniedError,
    anthropic.NotFoundError,
)


class MissingCredentialsError(Exception):
    """No API key or other credentials were found."""


def create_client() -> anthropic.Anthropic:
    load_dotenv()
    client = anthropic.Anthropic(max_retries=MAX_RETRIES)
    if not (client.api_key or client.auth_token or client.credentials):
        raise MissingCredentialsError(
            "no API key found: copy .env.example to .env and add your key"
        )
    return client
