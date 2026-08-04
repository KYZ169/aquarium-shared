"""アクアリウム管理鯖への通知モジュール（全BOT共有）"""
import os
import sys
import asyncio
import traceback
import time
from datetime import datetime, timezone, timedelta
from pathlib import Path

import aiohttp
import discord

from common.config_loader import get_channel_id_or_none

HEARTBEAT_DIR = Path("/tmp/bot_heartbeat")

JST = timezone(timedelta(hours=9))

SYSTEM_CH_ID     = 0
AQ_ACTIVITY_CH   = 0
AQ_GAME_CH       = 0
AQ_ANON_CH       = 0
AQ_USER_VOICE_CH = 0

_client = None
_bot_name = ""
_webhook_urls: dict[int, str] = {}
_default_webhook_url = ""

# エラーレートリミット: (bot_name, error_type) -> 最後にエラー送信したmonotonic時刻
_last_error_time: dict[tuple, float] = {}
ERROR_COOLDOWN = 60.0  # 同一BOT・同一エラー種別は60秒に1回まで

# 切断→即RESUME検知用: bot_name -> 直近の切断トークン（sentinelオブジェクト）
_disconnect_token: dict[str, object] = {}
DISCONNECT_GRACE_SECONDS = 30.0  # この秒数以内にon_resumedが来れば実害なしとして通知しない

# 切断通知レートリミット: bot_name -> 最後に通知送信したmonotonic時刻
_last_disconnect_time: dict[str, float] = {}
DISCONNECT_COOLDOWN = 300.0  # grace期間をすり抜けた本物の切断でも、同一BOTは5分に1回まで

# エラー頻度追跡: (bot_name, error_type) -> [monotonic timestamps]（過去1時間分）
_error_count_log: dict[tuple, list] = {}
ERROR_ESCALATE_THRESHOLD = 5  # 1時間5件以上でエスカレーション

# 起動済みBOT登録: bot_name -> 起動時刻（JSTテキスト）
_bot_registry: dict[str, str] = {}

# View/Modalのグローバルon_errorパッチが適用済みか
_view_modal_patched = False


def set_client(c):
    global _client, SYSTEM_CH_ID, AQ_ACTIVITY_CH, AQ_GAME_CH, AQ_ANON_CH, AQ_USER_VOICE_CH
    global _webhook_urls, _default_webhook_url
    _client = c
    SYSTEM_CH_ID     = get_channel_id_or_none("mgmt.system")      or 0
    AQ_ACTIVITY_CH   = get_channel_id_or_none("mgmt.aq_activity") or 0
    AQ_GAME_CH       = get_channel_id_or_none("mgmt.aq_game")     or 0
    AQ_ANON_CH       = get_channel_id_or_none("mgmt.aq_anon")     or 0
    AQ_USER_VOICE_CH = get_channel_id_or_none("mgmt.user_voice")  or 0

    # チャンネルごとに別Webhookを使う（Botが管理鯖に参加していなくても投稿できるように）。
    # 個別未設定のチャンネルはAQUALIUM_MGMT_WEBHOOK_URL（共通フォールバック）を使う。
    _default_webhook_url = os.getenv("AQUALIUM_MGMT_WEBHOOK_URL", "").strip()
    _webhook_urls = {}
    for channel_id, env_key in (
        (SYSTEM_CH_ID, "AQUALIUM_MGMT_WEBHOOK_URL_SYSTEM"),
        (AQ_ACTIVITY_CH, "AQUALIUM_MGMT_WEBHOOK_URL_ACTIVITY"),
        (AQ_GAME_CH, "AQUALIUM_MGMT_WEBHOOK_URL_GAME"),
        (AQ_ANON_CH, "AQUALIUM_MGMT_WEBHOOK_URL_ANON"),
        (AQ_USER_VOICE_CH, "AQUALIUM_MGMT_WEBHOOK_URL_USER_VOICE"),
    ):
        url = os.getenv(env_key, "").strip()
        if channel_id and url:
            _webhook_urls[channel_id] = url


set_bot = set_client


def _now_jst() -> str:
    return datetime.now(JST).strftime("%Y-%m-%d %H:%M:%S JST")


async def _send_via_webhook(channel_id: int, content: str) -> bool:
    """Discord Webhookへ直接POSTする。成功したらTrue。"""
    url = _webhook_urls.get(channel_id) or _default_webhook_url
    if not url:
        return False
    try:
        async with aiohttp.ClientSession() as session:
            async with session.post(
                url, json={"content": content[:2000]}, timeout=aiohttp.ClientTimeout(total=10)
            ) as resp:
                return resp.status in (200, 204)
    except Exception:
        return False


async def _send_via_channel(channel_id: int, content: str) -> bool:
    if not _client or not channel_id:
        return False
    try:
        ch = _client.get_channel(channel_id) or await _client.fetch_channel(channel_id)
        if ch:
            await ch.send(content[:2000])
            return True
    except Exception:
        pass
    return False


async def _send(channel_id: int, content: str):
    """Webhookが設定されていれば優先、失敗/未設定ならBotクライアント経由にフォールバック。"""
    if await _send_via_webhook(channel_id, content):
        return
    await _send_via_channel(channel_id, content)


async def on_startup(bot_name: str):
    _bot_registry[bot_name] = _now_jst()
    await _send(SYSTEM_CH_ID, f"✅ **{bot_name}** 起動しました `{_now_jst()}`")


async def on_shutdown(bot_name: str):
    _bot_registry.pop(bot_name, None)
    await _send(SYSTEM_CH_ID, f"⏹ **{bot_name}** 停止しました `{_now_jst()}`")


_suppressed_disconnect_count: dict[str, int] = {}


async def on_unexpected_disconnect(bot_name: str):
    """discord.pyのon_disconnectは瞬断→即RESUMEでも毎回発火する。
    DISCONNECT_GRACE_SECONDS以内にon_resumedが来れば実害なしとして通知しない。
    それでも復旧しなかった場合のみ、DISCONNECT_COOLDOWNでレート制限して通知する。"""
    token = object()
    _disconnect_token[bot_name] = token
    await asyncio.sleep(DISCONNECT_GRACE_SECONDS)
    if _disconnect_token.get(bot_name) is not token:
        return  # on_resumedで解消済み、または後続の切断に上書きされた

    now = time.monotonic()
    last = _last_disconnect_time.get(bot_name, 0)
    if now - last < DISCONNECT_COOLDOWN:
        _suppressed_disconnect_count[bot_name] = _suppressed_disconnect_count.get(bot_name, 0) + 1
        return
    _last_disconnect_time[bot_name] = now
    suppressed = _suppressed_disconnect_count.pop(bot_name, 0)
    note = f"（直近{int(DISCONNECT_COOLDOWN // 60)}分間に他{suppressed}回抑制）" if suppressed else ""
    await _send(
        SYSTEM_CH_ID,
        f"⚠️ **{bot_name}** 切断から{int(DISCONNECT_GRACE_SECONDS)}秒以上復旧していません `{_now_jst()}`{note}",
    )


async def on_resumed(bot_name: str):
    """discord.pyのon_resumedから呼ぶ。切断が実害なく自動復旧したことを示すため、
    保留中の切断通知（あれば）をキャンセルする。"""
    _disconnect_token.pop(bot_name, None)


async def on_error(bot_name: str, error: Exception, context: str = ""):
    key = (bot_name, type(error).__name__)
    now = time.monotonic()
    if now - _last_error_time.get(key, 0) < ERROR_COOLDOWN:
        return
    _last_error_time[key] = now

    # 頻度追跡（bot_name・エラー種別ごとに過去1時間分のみ保持）
    log = _error_count_log.setdefault(key, [])
    log.append(now)
    _error_count_log[key] = [t for t in log if now - t < 3600]

    tb = "".join(traceback.format_exception(type(error), error, error.__traceback__))[-800:]
    msg = (
        f"🔴 **{bot_name}** エラー発生 `{_now_jst()}`\n"
        f"{'`' + context + '`' + chr(10) if context else ''}"
        f"```\n{tb}\n```"
    )

    count = len(_error_count_log[key])
    if count >= ERROR_ESCALATE_THRESHOLD:
        msg += f"\n🚨 **1時間以内に「{type(error).__name__}」が {count} 件発生しています。要確認**"

    await _send(SYSTEM_CH_ID, msg)


async def on_activity(bot_name: str, detail: str):
    await _send(AQ_ACTIVITY_CH,
        f"📌 **{bot_name}** `{_now_jst()}`\n{detail}"
    )


async def on_member_join(guild_name: str, member_name: str, member_count: int):
    await _send(AQ_ACTIVITY_CH,
        f"👋 **メンバー参加** `{_now_jst()}`\n"
        f"{guild_name} / {member_name}（現在 {member_count} 人）"
    )


async def on_member_leave(guild_name: str, member_name: str, member_count: int):
    await _send(AQ_ACTIVITY_CH,
        f"🚪 **メンバー退出** `{_now_jst()}`\n"
        f"{guild_name} / {member_name}（現在 {member_count} 人）"
    )


async def on_channel_create(channel_name: str, guild_name: str, ch_type: str = "テキスト"):
    await _send(AQ_ACTIVITY_CH,
        f"📢 **チャンネル作成** `{_now_jst()}`\n"
        f"{guild_name} / #{channel_name}（{ch_type}）"
    )


async def on_channel_delete(channel_name: str, guild_name: str):
    await _send(AQ_ACTIVITY_CH,
        f"🗑️ **チャンネル削除** `{_now_jst()}`\n"
        f"{guild_name} / #{channel_name}"
    )


async def on_jackpot(user_name: str, bet: int, payout: int, currency: str):
    await _send(AQ_GAME_CH,
        f"🎰 **ジャックポット！** `{_now_jst()}`\n"
        f"ユーザー：{user_name}\nベット：{bet:,} {currency} → 払戻：{payout:,} {currency}"
    )


async def on_big_win(user_name: str, bet: int, payout: int, currency: str, multiplier: float):
    if multiplier < 10:
        return
    await _send(AQ_GAME_CH,
        f"🎯 **ビッグウィン！** `{_now_jst()}`\n"
        f"ユーザー：{user_name} / {multiplier:.0f}倍 / {bet:,}→{payout:,} {currency}"
    )


async def on_game_result(game_name: str, winner: str, detail: str = ""):
    await _send(AQ_GAME_CH,
        f"🃏 **{game_name}終了** `{_now_jst()}`\n"
        f"勝者：{winner}" + (f"\n{detail}" if detail else "")
    )


async def _heartbeat_loop(bot_name: str, interval: int):
    HEARTBEAT_DIR.mkdir(exist_ok=True)
    await asyncio.sleep(interval)
    while True:
        await _send(SYSTEM_CH_ID, f"💓 **{bot_name}** 稼働中 `{_now_jst()}`")
        (HEARTBEAT_DIR / bot_name).write_text(str(time.time()))
        await asyncio.sleep(interval)


async def start_heartbeat(bot_name: str, interval: int = 3600):
    asyncio.create_task(_heartbeat_loop(bot_name, interval))


async def _daily_summary_loop(report_hour_jst: int):
    """毎日指定時刻（JST）にBOT稼働状況サマリーを送信"""
    while True:
        now = datetime.now(JST)
        target = now.replace(hour=report_hour_jst, minute=0, second=0, microsecond=0)
        if target <= now:
            target += timedelta(days=1)
        await asyncio.sleep((target - now).total_seconds())

        lines = [f"📊 **BOT日次稼働レポート** `{_now_jst()}`\n"]
        if _bot_registry:
            for name, started in sorted(_bot_registry.items()):
                lines.append(f"✅ {name}　起動：{started}")
        else:
            lines.append("（稼働情報なし）")

        await _send(SYSTEM_CH_ID, "\n".join(lines))


async def start_daily_summary(bot_name: str, report_hour_jst: int = 9):
    """1BOTだけ呼び出す（invite-keeper推奨）"""
    asyncio.create_task(_daily_summary_loop(report_hour_jst))


async def on_slot_daily_report(
    game_name: str,
    date_label: str,
    total_bet: int,
    total_payout: int,
    spin_count: int,
    active_users: int = 0,
):
    """スロットの日次RTPレポートをゲームログチャンネルに投稿する。"""
    rtp = f"{total_payout / total_bet * 100:.2f}%" if total_bet > 0 else "—"
    net = total_payout - total_bet
    net_sign = "+" if net >= 0 else ""
    msg = (
        f"📊 **[{game_name}] 日次RTPレポート — {date_label}**\n"
        f"スピン数：{spin_count:,} 回　"
        f"{'　アクティブ：' + str(active_users) + ' 人' if active_users else ''}\n"
        f"総ベット：{total_bet:,} shell\n"
        f"総ペイアウト：{total_payout:,} shell\n"
        f"差引（胴元）：{net_sign}{-net:,} shell\n"
        f"**RTP：{rtp}**"
    )
    await _send(AQ_GAME_CH, msg)


def register_tree_error_handler(tree, bot_name: str) -> None:
    """CommandTree にグローバルエラーハンドラを登録する。
    on_ready 内で一度呼ぶだけで、スラッシュコマンドエラーを自動で on_error に転送する。
    既にカスタムハンドラが設定されている場合は何もしない。
    """
    from discord import app_commands

    if tree.on_error is not app_commands.CommandTree.on_error:
        return  # 既にカスタムハンドラが設定済み

    async def _handler(interaction, error: Exception) -> None:
        await on_error(bot_name, error,
                       str(getattr(interaction, "command", None) or ""))

    tree.on_error = _handler


_ERROR_USER_MESSAGE = "⚠️ 内部エラーが発生しました。しばらくしてからもう一度お試しください。"


def _patch_view_and_modal_error_handlers(bot_name: str) -> None:
    """discord.ui.View / discord.ui.Modal のデフォルトon_errorをグローバルに差し替える。

    個別にon_errorをoverrideしているサブクラス（hyoka_botのSafeViewMixin等）には
    影響しない（MROで自身の実装が優先される）。on_ready内から呼ぶこと
    （import時の副作用を避けるため、モジュールレベルでは実行しない）。プロセス内で1回のみ適用。
    """
    global _view_modal_patched, _bot_name
    _bot_name = bot_name
    if _view_modal_patched:
        return
    _view_modal_patched = True

    _orig_view_on_error = discord.ui.View.on_error
    _orig_modal_on_error = discord.ui.Modal.on_error

    async def _view_on_error(self, interaction, error, item):
        try:
            await _orig_view_on_error(self, interaction, error, item)
        except Exception:
            pass
        await on_error(_bot_name, error, f"View:{type(self).__name__} Item:{type(item).__name__}")
        try:
            if not interaction.response.is_done():
                await interaction.response.send_message(_ERROR_USER_MESSAGE, ephemeral=True)
        except Exception:
            pass

    async def _modal_on_error(self, interaction, error):
        try:
            await _orig_modal_on_error(self, interaction, error)
        except Exception:
            pass
        await on_error(_bot_name, error, f"Modal:{type(self).__name__}")
        try:
            if not interaction.response.is_done():
                await interaction.response.send_message(_ERROR_USER_MESSAGE, ephemeral=True)
        except Exception:
            pass

    discord.ui.View.on_error = _view_on_error
    discord.ui.Modal.on_error = _modal_on_error


def install_client_on_error(client, bot_name: str) -> None:
    """Client低レベルon_error（イベントハンドラ内の未捕捉例外）を共通レポーターに転送する。

    既にBot側でon_errorが定義されている場合は何もしない
    （@client.event等によるインスタンス属性 / サブクラスでのoverride、いずれも検知する）。
    """
    if "on_error" in vars(client):
        return  # @client.event 等でインスタンス属性として既に設定済み
    if type(client).on_error is not discord.Client.on_error:
        return  # サブクラスでoverride済み

    async def _on_error(event_method, *args, **kwargs):
        exc_info = sys.exc_info()
        error = exc_info[1] if exc_info[1] is not None else RuntimeError(f"unknown error in {event_method}")
        await on_error(bot_name, error, f"event:{event_method}")

    client.on_error = _on_error


def install_global_error_handlers(client, bot_name: str, tree=None) -> None:
    """View/Modal/低レベルon_error/CommandTreeエラーをまとめて配線する。

    bot_base.on_ready_start から呼ばれる（公開APIとして直接呼び出しても良い）。
    """
    _patch_view_and_modal_error_handlers(bot_name)
    install_client_on_error(client, bot_name)
    if tree is not None:
        register_tree_error_handler(tree, bot_name)
