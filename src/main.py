"""Plugin entry point: the runtime calls ``get_plugin()`` after importing this module."""

from musicare_lyrics_plugin_sdk import BaseLyricsPlugin

from .plugin import LrclibPlugin


def get_plugin() -> BaseLyricsPlugin:
    return LrclibPlugin()
