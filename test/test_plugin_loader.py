"""The entry point the runtime imports must satisfy the SDK contract."""

import json
from pathlib import Path

from musicare_lyrics_plugin_sdk import CONTRACT_VERSION, BaseLyricsPlugin, ILyrics

from src.main import get_plugin
from src.plugin import USER_AGENT

_MANIFEST = json.loads((Path(__file__).resolve().parent.parent / "plugin.json").read_text())


def test_get_plugin_returns_a_lyrics_plugin():
    plugin = get_plugin()

    assert isinstance(plugin, BaseLyricsPlugin)
    assert plugin.id == "org.musicare.lyrics.lrclib"
    assert plugin.name == "LRCLIB Lyrics"
    # The runtime reports ``plugin.version`` while the build validates ``plugin.json``:
    # two separate sources that must never drift.
    assert plugin.version == _MANIFEST["version"]
    assert _MANIFEST["version"] in USER_AGENT
    assert plugin.lyrics._lrclib._client._user_agent == USER_AGENT


def test_manifest_declares_the_installed_sdk_contract():
    # The host gates loading on ``pluginSdkVersion``; the plugin runs against the SDK it
    # imports, so a bump on one side alone has to fail here, not on a device.
    assert _MANIFEST["pluginSdkVersion"] == CONTRACT_VERSION


def test_the_capability_behaves_without_network():
    plugin = get_plugin()

    assert isinstance(plugin.lyrics, ILyrics)
    assert plugin.lyrics.languages()
    # No auth: the slot has no account, so the runtime answers ``unsupported``.
    assert not hasattr(plugin, "_auth")
