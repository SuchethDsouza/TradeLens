"""Fixtures for the ported company-research tests: synthetic provider, and a logged-in client."""
import pytest

from tests.conftest import make_user


@pytest.fixture
def rclient(client):
    make_user(client, "researcher@example.com", "Researcher")
    return client


@pytest.fixture
def provider(research_provider):
    return research_provider
