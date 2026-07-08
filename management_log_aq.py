"""アクアリウム管理鯖への通知モジュール（全BOT共有）"""
import os
import asyncio
import traceback
import time
from datetime import datetime, timezone, timedelta
from pathlib import Path

from common.config_loader import get_channel_id_or_none

HEARTBEAT_DIR = Path("/tmp/bot_heartbeat")

JST = timezone(timedelta(hours=9))

SYSTEM_CH_ID     = 0
AQ_ACTIVITY_CH   = 0
AQ_GAME_CH       = 0
AQ_ANON_CH       = 0
AQ_USER_VOICE_CH = 0

_client = None

# エラーレートリミット: bot_name -> 最後にエラー送信したmonotonic時刻
_last_error_time: dict[str, float] = {}
ERROR_COOLDOWN = 60.0  # 同一BOTのエラーは60秒に1回まで

# エラー頻度追跡: bot_name -> [monotonic timestamps]（過去1時間分）
_error_count_log: dict[str, list] = {}
ERROR_ESCALATE_THRESHOLD = 5  # 1時間5件以上でエスカレーション

# 起動済みBOT登録: bot_name -> 起動時刻（JSTテキスト）
_bot_registry: dict[str, str] = {}


def set_client(c):
    global _client, SYSTEM_CH_ID, AQ_ACTIVITY_CH, AQ_GAME_CH, AQ_ANON_CH, AQ_USER_VOICE_CH
    _client = c
    SYSTEM_CH_ID     = get_channel_id_or_none("mgmt.system")      or 0
    AQ_ACTIVITY_CH   = get_channel_id_or_none("mgmt.aq_activity") or 0
    AQ_GAME_CH       = get_channel_id_or_none("mgmt.aq_game")     or 0
    AQ_ANON_CH       = get_channel_id_or_none("mgmt.aq_anon")     or 0
    AQ_USER_VOICE_CH = get_channel_id_or_none("mgmt.user_voice")  or 0


set_bot = set_client


def _now_jst() -> str:
    return datetime.now(JST).strftime("%Y-%m-%d %H:%M:%S JST")


async def _send(channel_id: int, content: str):
    if not _client or not channel_id:
        return
    try:
        ch = _client.get_channel(channel_id) or await _client.fetch_channel(channel_id)
        if ch:
            await ch.send(content[:2000])
    except Exception:
        pass


async def on_startup(bot_name: str):
    _bot_registry[bot_name] = _now_jst()
    await _send(SYSTEM_CH_ID, f"✅ **{bot_name}** 起動しました `{_now_jst()}`")


async def on_shutdown(bot_name: str):
    _bot_registry.pop(bot_name, None)
    await _send(SYSTEM_CH_ID, f"⏹ **{bot_name}** 停止しました `{_now_jst()}`")


async def on_unexpected_disconnect(bot_name: str):
    await _send(SYSTEM_CH_ID, f"⚠️ **{bot_name}** 予期しない切断が発生しました `{_now_jst()}`")


async def on_error(bot_name: str, error: Exception, context: str = ""):
    now = time.monotonic()
    if now - _last_error_time.get(bot_name, 0) < ERROR_COOLDOWN:
        return
    _last_error_time[bot_name] = now

    # 頻度追跡（過去1時間分のみ保持）
    log = _error_count_log.setdefault(bot_name, [])
    log.append(now)
    _error_count_log[bot_name] = [t for t in log if now - t < 3600]

    tb = "".join(traceback.format_exception(type(error), error, error.__traceback__))[-800:]
    msg = (
        f"🔴 **{bot_name}** エラー発生 `{_now_jst()}`\n"
        f"{'`' + context + '`' + chr(10) if context else ''}"
        f"```\n{tb}\n```"
    )

    count = len(_error_count_log[bot_name])
    if count >= ERROR_ESCALATE_THRESHOLD:
        msg += f"\n🚨 **1時間以内に {count} 件のエラーが発生しています。要確認**"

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
