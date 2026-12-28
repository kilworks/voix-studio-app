"""The voices come with the model: once it is downloaded the engine is offline and could not fetch one."""

from unittest import mock

import pytest

from backend.backends import kokoro_backend


@pytest.mark.parametrize("cached, fetched", [(False, 1), (True, 0)])
def test_downloading_kokoro_brings_its_voices(monkeypatch, cached, fetched):
    import huggingface_hub
    kokoro = pytest.importorskip("kokoro")  # not in the light environment of scripts/dev.py

    backend = kokoro_backend.KokoroTTSBackend()
    monkeypatch.setattr(backend, "_is_model_cached", lambda *a: cached)
    monkeypatch.setattr(kokoro, "KModel", mock.MagicMock())
    with mock.patch.object(huggingface_hub, "snapshot_download") as download:
        backend._load_model_sync()
    assert download.call_count == fetched
    if fetched:
        assert download.call_args.kwargs["allow_patterns"] == ["voices/*.pt"]
