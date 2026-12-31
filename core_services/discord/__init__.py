"""Discord notification submodule — bot API and webhook support."""

from __future__ import annotations


def __getattr__(name: str) -> object:
    if name == "DiscordNotifier":
        from core_services.discord.discord_service import DiscordNotifier

        return DiscordNotifier
    if name == "DiscordNotificationError":
        from core_services.discord.discord_service import DiscordNotificationError

        return DiscordNotificationError
    if name == "DiscordEmbed":
        from core_services.discord.discord_service import DiscordEmbed

        return DiscordEmbed
    if name == "load_discord_webhook":
        from core_services.discord.discord_service import load_discord_webhook

        return load_discord_webhook
    if name == "DEFAULT_DISCORD_ENV_PATH":
        from core_services.discord.discord_service import DEFAULT_DISCORD_ENV_PATH

        return DEFAULT_DISCORD_ENV_PATH
    raise AttributeError(f"module 'core_services.discord' has no attribute {name!r}")
