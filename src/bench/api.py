"""Creates the real Anthropic client."""

import anthropic
from dotenv import load_dotenv


class MissingCredentialsError(Exception):
    """No API key or other credentials were found."""


def create_client() -> anthropic.Anthropic:
    load_dotenv()
    client = anthropic.Anthropic()
    if not (client.api_key or client.auth_token or client.credentials):
        raise MissingCredentialsError(
            "no API key found: copy .env.example to .env and add your key"
        )
    return client
