from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
import requests

from core_services.discord.discord_service import (
    DiscordNotificationError,
    DiscordNotifier,
    load_discord_webhook,
)


class TestDiscordNotifierInit:
    def test_init_raises_when_neither_token_nor_webhook_provided(self) -> None:
        with pytest.raises(
            ValueError, match="Either 'bot_token' or 'webhook_url' must be provided"
        ):
            DiscordNotifier()

    def test_init_with_bot_token(self) -> None:
        notifier = DiscordNotifier(bot_token="test_bot_token")  # noqa: S106
        assert notifier.bot_token == "test_bot_token"  # noqa: S105
        assert notifier.webhook_url is None
        assert notifier.timeout == 10.0

    def test_init_with_webhook_url(self) -> None:
        url = "https://discord.com/api/webhooks/123/xyz"
        notifier = DiscordNotifier(webhook_url=url, timeout=5.0)
        assert notifier.webhook_url == url
        assert notifier.bot_token is None
        assert notifier.timeout == 5.0

    def test_from_env_with_explicit_file(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("INFRA_ALERTS_DISCORD_WEBHOOK", raising=False)
        discord_env = tmp_path / "discord.env"
        discord_env.write_text(
            'INFRA_ALERTS_DISCORD_WEBHOOK="https://discord.com/api/webhooks/env/xyz"\n',
            encoding="utf-8",
        )
        notifier = DiscordNotifier.from_env(discord_env)
        assert notifier.webhook_url == "https://discord.com/api/webhooks/env/xyz"

    def test_load_discord_webhook_prefers_existing_environ(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv(
            "INFRA_ALERTS_DISCORD_WEBHOOK", "https://discord.com/api/webhooks/env-key"
        )
        discord_env = tmp_path / "discord.env"
        discord_env.write_text(
            'INFRA_ALERTS_DISCORD_WEBHOOK="https://discord.com/api/webhooks/file-key"\n',
            encoding="utf-8",
        )
        assert load_discord_webhook(discord_env) == "https://discord.com/api/webhooks/env-key"


class TestDiscordNotifierContextManager:
    def test_context_manager_lifecycle(self) -> None:
        url = "https://discord.com/api/webhooks/123/xyz"
        with patch.object(requests.Session, "close") as mock_close:
            with DiscordNotifier(webhook_url=url) as notifier:
                assert isinstance(notifier, DiscordNotifier)
            mock_close.assert_called_once()


class TestDiscordNotifierSendMessage:
    def test_send_message_raises_on_empty_content_and_embeds(self) -> None:
        notifier = DiscordNotifier(webhook_url="https://discord.com/api/webhooks/123/xyz")
        with pytest.raises(ValueError, match="'content' or at least one embed is required"):
            notifier.send_message(content="", embeds=None)

    def test_send_message_bot_token_requires_channel_id(self) -> None:
        notifier = DiscordNotifier(bot_token="token_123")  # noqa: S106
        with pytest.raises(ValueError, match="'channel_id' is required when using a bot token"):
            notifier.send_message(content="Hello", channel_id=None)

    def test_send_message_bot_token_payload_and_headers(self) -> None:
        notifier = DiscordNotifier(bot_token="token_123")  # noqa: S106
        mock_response = MagicMock(status_code=200)

        with patch.object(notifier.session, "post", return_value=mock_response) as mock_post:
            notifier.send_message(
                content="Alert message",
                channel_id="chan_999",
                embeds=[{"title": "Job Failed"}],
            )

            mock_post.assert_called_once_with(
                "https://discord.com/api/v10/channels/chan_999/messages",
                json={"content": "Alert message", "embeds": [{"title": "Job Failed"}]},
                headers={
                    "Content-Type": "application/json",
                    "Authorization": "Bot token_123",
                },
                timeout=10.0,
            )

    def test_send_message_webhook_success_codes(self) -> None:
        url = "https://discord.com/api/webhooks/123/xyz"
        notifier = DiscordNotifier(webhook_url=url)

        for status in (200, 201, 204):
            mock_response = MagicMock(status_code=status)
            with patch.object(notifier.session, "post", return_value=mock_response) as mock_post:
                notifier.send_message(content="Webhook test")
                mock_post.assert_called_once_with(
                    url,
                    json={"content": "Webhook test"},
                    headers={"Content-Type": "application/json"},
                    timeout=10.0,
                )

    def test_send_message_rate_limit_extracts_retry_after(self) -> None:
        notifier = DiscordNotifier(webhook_url="https://discord.com/api/webhooks/123/xyz")
        mock_response = MagicMock(status_code=429)
        mock_response.json.return_value = {"retry_after": 4.5}

        with (
            patch.object(notifier.session, "post", return_value=mock_response),
            pytest.raises(
                DiscordNotificationError,
                match=r"Rate limited by Discord API\. retry_after=4\.5s",
            ),
        ):
            notifier.send_message(content="Spamming")

    def test_send_message_rate_limit_missing_retry_after(self) -> None:
        notifier = DiscordNotifier(webhook_url="https://discord.com/api/webhooks/123/xyz")
        mock_response = MagicMock(status_code=429)
        mock_response.json.return_value = {}

        with (
            patch.object(notifier.session, "post", return_value=mock_response),
            pytest.raises(
                DiscordNotificationError,
                match=r"Rate limited by Discord API\. retry_after=unknown",
            ),
        ):
            notifier.send_message(content="Spamming")

    def test_send_message_http_error_status(self) -> None:
        notifier = DiscordNotifier(webhook_url="https://discord.com/api/webhooks/123/xyz")
        mock_response = MagicMock(status_code=401, text="Unauthorized token")

        with (
            patch.object(notifier.session, "post", return_value=mock_response),
            pytest.raises(
                DiscordNotificationError,
                match=r"HTTP 401 from Discord API: Unauthorized token",
            ),
        ):
            notifier.send_message(content="Invalid")

    def test_send_message_network_request_exception(self) -> None:
        notifier = DiscordNotifier(webhook_url="https://discord.com/api/webhooks/123/xyz")
        timeout_exc = requests.exceptions.ConnectTimeout("Connection timed out")
        with (
            patch.object(notifier.session, "post", side_effect=timeout_exc),
            pytest.raises(
                DiscordNotificationError,
                match="Network error while sending Discord notification",
            ),
        ):
            notifier.send_message(content="Timeout")


def test_send_message_embed_only_payload() -> None:
    """Verifies that sending embeds without message content succeeds."""
    url = "https://discord.com/api/webhooks/123/xyz"
    notifier = DiscordNotifier(webhook_url=url)
    mock_resp = MagicMock(status_code=204)

    with patch.object(notifier.session, "post", return_value=mock_resp) as mock_post:
        notifier.send_message(embeds=[{"title": "Automated Alert"}])
        mock_post.assert_called_once_with(
            url,
            json={"embeds": [{"title": "Automated Alert"}]},
            headers={"Content-Type": "application/json"},
            timeout=10.0,
        )
