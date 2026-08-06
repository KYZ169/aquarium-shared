"""Bot起動ボイラープレート共通化モジュール（management_log_aq.pyを土台に切り出し）

各BotのDiscordクライアント初期化・.env読込・management_log_aq配線を
関数単位で提供する。discord.Client/commands.Botどちらの構成にも対応するため、
クラス階層は強制しない（既存Botのアーキテクチャが discord.Client 直利用 /
commands.Bot 継承 / cog構成 など様々なため）。

使用方法:
    import os
    import sys
    sys.path.insert(0, os.environ.get("AQUALIUM_SHARED_DIR", "/home/user1/𝓐𝒒𝒖𝒂𝒓𝒊𝒖𝒎/shared"))
    from bot_base import ml, load_env, require_token, on_ready_start, on_ready_complete, wrap_close, on_disconnect_notify, reject_wrong_guild
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Optional, Sequence

import discord
from dotenv import load_dotenv

import management_log_aq as ml
from common.config_loader import get_guild_id


def load_env(base_dir: Path, override: bool = True) -> None:
    """<base_dir>/.env を読み込む。"""
    load_dotenv(dotenv_path=base_dir / ".env", override=override)


def require_token(env_keys: Sequence[str] = ("DISCORD_TOKEN", "BOT_TOKEN")) -> str:
    """指定した環境変数キーを順に見てBotトークンを取得する。見つからなければ起動を中止する。"""
    for key in env_keys:
        token = (os.getenv(key) or "").strip()
        if token:
            return token
    raise SystemExit(f"{' / '.join(env_keys)} のいずれも未設定です。.env に設定してください。")


async def on_ready_start(
    client: discord.Client,
    bot_name: str,
    tree: Optional[discord.app_commands.CommandTree] = None,
) -> None:
    """on_readyの先頭で1回awaitする。起動通知と各種エラーハンドラ登録（CommandTree /
    View・Modal / 低レベルon_error）を行う。"""
    ml.set_client(client)
    await ml.on_startup(bot_name)
    ml.install_global_error_handlers(client, bot_name, tree)


async def on_ready_complete(bot_name: str) -> None:
    """on_readyの末尾（コマンド同期・View復元などが全て終わった後）で1回awaitする。"""
    await ml.start_heartbeat(bot_name)


def wrap_close(client: discord.Client, bot_name: str) -> None:
    """discord.Client を直接使うBot向け: client.close() に停止通知を挟む。
    commands.Bot継承のBotは代わりに close() をoverrideして on_shutdown_notify() を呼ぶこと。
    """
    orig_close = client.close

    async def _close():
        await ml.on_shutdown(bot_name)
        await orig_close()

    client.close = _close


async def on_shutdown_notify(bot_name: str) -> None:
    """commands.Bot継承のBotのclose()overrideから呼ぶ。"""
    await ml.on_shutdown(bot_name)


async def reject_wrong_guild(interaction: discord.Interaction) -> bool:
    """guild_config.json で設定されたギルド以外からの操作を拒否する共通ガード。

    各Botのコマンド/ボタン/モーダルのハンドラ冒頭で
    `if not await reject_wrong_guild(interaction): return`
    のように使う。True=許可（処理続行）、False=拒否済み（呼び出し側は即returnする）。
    """
    allowed_guild_id = get_guild_id()
    if interaction.guild and interaction.guild.id == allowed_guild_id:
        return True
    message = f"このBOTは指定サーバー専用です。対象サーバーID: `{allowed_guild_id}`"
    if interaction.response.is_done():
        await interaction.followup.send(message, ephemeral=True)
    else:
        await interaction.response.send_message(message, ephemeral=True)
    return False


async def on_disconnect_notify(bot_name: str) -> None:
    """on_disconnectイベントから呼ぶ。"""
    await ml.on_unexpected_disconnect(bot_name)


async def on_resumed_notify(bot_name: str) -> None:
    """on_resumedイベントから呼ぶ。切断からの自動復旧を検知し、保留中の切断通知を取り消す。"""
    await ml.on_resumed(bot_name)
