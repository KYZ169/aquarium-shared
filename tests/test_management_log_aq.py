"""management_log_aq.py の新機能(Webhook配信・レート制限キー)のユニットテスト。

実ネットワーク・実Discord接続は一切行わない(aiohttpはモックに差し替える)。
pytest-asyncioを追加しないため、非同期関数は asyncio.run() で同期的に実行する。
"""
import asyncio
import os
import sys
from pathlib import Path

import discord
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import management_log_aq as ml


class _FakeResponse:
    def __init__(self, status):
        self.status = status

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


class _FakeSession:
    def __init__(self, status=204, raise_exc=None):
        self._status = status
        self._raise_exc = raise_exc

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    def post(self, *args, **kwargs):
        if self._raise_exc:
            raise self._raise_exc
        return _FakeResponse(self._status)


@pytest.fixture(autouse=True)
def _reset_state(monkeypatch):
    """各テストの前にモジュール状態をリセットする。"""
    ml._last_error_time.clear()
    ml._error_count_log.clear()
    monkeypatch.setattr(ml, "_default_webhook_url", "", raising=False)
    monkeypatch.setattr(ml, "_webhook_urls", {}, raising=False)
    monkeypatch.setattr(ml, "_client", None, raising=False)
    monkeypatch.setattr(ml, "SYSTEM_CH_ID", 123, raising=False)
    yield


def test_rate_limit_key_is_per_error_type(monkeypatch):
    """同一bot・別種のエラーは、同じ60秒枠内でも両方通知されること。"""
    sent = []

    async def _fake_send(channel_id, content):
        sent.append(content)

    monkeypatch.setattr(ml, "_send", _fake_send)

    async def _run():
        await ml.on_error("test-bot", ValueError("a"))
        await ml.on_error("test-bot", TypeError("b"))

    asyncio.run(_run())
    assert len(sent) == 2


def test_rate_limit_still_blocks_same_error_type(monkeypatch):
    """同一bot・同種のエラーは、60秒以内なら2回目が抑制されること。"""
    sent = []

    async def _fake_send(channel_id, content):
        sent.append(content)

    monkeypatch.setattr(ml, "_send", _fake_send)

    async def _run():
        await ml.on_error("test-bot", ValueError("a"))
        await ml.on_error("test-bot", ValueError("b"))

    asyncio.run(_run())
    assert len(sent) == 1


def test_webhook_success_skips_channel_send(monkeypatch):
    calls = {"webhook": 0, "channel": 0}

    monkeypatch.setattr(ml, "_default_webhook_url", "https://example.invalid/webhook")
    monkeypatch.setattr(ml, "aiohttp", type("_M", (), {
        "ClientSession": staticmethod(lambda: _FakeSession(status=204)),
        "ClientTimeout": staticmethod(lambda **kw: None),
    })())

    async def _fake_channel(channel_id, content):
        calls["channel"] += 1
        return True

    monkeypatch.setattr(ml, "_send_via_channel", _fake_channel)

    asyncio.run(ml._send(123, "hello"))
    assert calls["channel"] == 0


def test_webhook_failure_falls_back_to_channel_send(monkeypatch):
    calls = {"channel": 0}

    monkeypatch.setattr(ml, "_default_webhook_url", "https://example.invalid/webhook")
    monkeypatch.setattr(ml, "aiohttp", type("_M", (), {
        "ClientSession": staticmethod(lambda: _FakeSession(raise_exc=RuntimeError("boom"))),
        "ClientTimeout": staticmethod(lambda **kw: None),
    })())

    async def _fake_channel(channel_id, content):
        calls["channel"] += 1
        return True

    monkeypatch.setattr(ml, "_send_via_channel", _fake_channel)

    asyncio.run(ml._send(123, "hello"))
    assert calls["channel"] == 1


def test_webhook_not_configured_uses_channel_send(monkeypatch):
    calls = {"channel": 0}
    monkeypatch.setattr(ml, "_default_webhook_url", "")

    async def _fake_channel(channel_id, content):
        calls["channel"] += 1
        return True

    monkeypatch.setattr(ml, "_send_via_channel", _fake_channel)

    asyncio.run(ml._send(123, "hello"))
    assert calls["channel"] == 1


def test_view_and_modal_error_patch_reports_to_on_error(monkeypatch):
    """discord.ui.View / Modal のデフォルトon_errorが ml.on_error に転送されること。
    on_errorを個別にoverrideしないサブクラスに対する実際のdiscord.pyクラスで検証する。
    """
    reported = []

    async def _fake_on_error(bot_name, error, context=""):
        reported.append((bot_name, type(error).__name__, context))

    monkeypatch.setattr(ml, "on_error", _fake_on_error)
    monkeypatch.setattr(ml, "_view_modal_patched", False, raising=False)

    class _Resp:
        def is_done(self):
            return True

    class _Interaction:
        response = _Resp()

    class MyView(discord.ui.View):
        pass

    class MyModal(discord.ui.Modal, title="t"):
        pass

    async def _run():
        ml._patch_view_and_modal_error_handlers("smoke-bot")
        view = MyView()
        await view.on_error(_Interaction(), RuntimeError("boom"), object())
        modal = MyModal()
        await modal.on_error(_Interaction(), KeyError("k"))

    asyncio.run(_run())
    assert reported[0][:2] == ("smoke-bot", "RuntimeError")
    assert reported[1][:2] == ("smoke-bot", "KeyError")


def test_install_client_on_error_respects_existing_handlers(monkeypatch):
    """既にon_errorを持つClientには何もインストールしないこと(class override / instance両方)。"""

    class OverriddenClient(discord.Client):
        async def on_error(self, *a, **kw):
            pass

    c_overridden = object.__new__(OverriddenClient)
    ml.install_client_on_error(c_overridden, "smoke-bot")
    assert "on_error" not in vars(c_overridden)

    class PlainClient(discord.Client):
        pass

    c_plain = object.__new__(PlainClient)

    async def _preexisting(*a, **kw):
        pass

    c_plain.on_error = _preexisting  # @client.event 相当の事前登録を再現
    ml.install_client_on_error(c_plain, "smoke-bot")
    assert c_plain.on_error is _preexisting

    c_fresh = object.__new__(PlainClient)
    ml.install_client_on_error(c_fresh, "smoke-bot")
    assert "on_error" in vars(c_fresh)


def test_escalation_threshold_uses_per_error_type_count(monkeypatch):
    """エスカレーション件数表示が(bot_name, error種別)単位で数えられること。"""
    sent = []

    async def _fake_send(channel_id, content):
        sent.append(content)

    monkeypatch.setattr(ml, "_send", _fake_send)
    monkeypatch.setattr(ml, "ERROR_COOLDOWN", 0.0)

    async def _run():
        for _ in range(ml.ERROR_ESCALATE_THRESHOLD):
            await ml.on_error("test-bot", ValueError("x"))

    asyncio.run(_run())
    assert "🚨" in sent[-1]
