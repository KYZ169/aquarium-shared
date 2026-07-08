"""Embed生成の共通ユーティリティ。

色・Footer・Timestampの付与方法をBotごとにバラバラに書いていたのを統一するためのBuilder。
Phase4設計書（docs/phase4_service_layer_design_2026-07-04.md）の
「UI統一案」で定義したカラーパレットをそのまま採用している。

**注意**: 既に本番で使われている大量の既存Embed（ゲームUI等、意図的に個別の色を
選んでいるもの）を一括で塗り替えるものではない。新規パネル・新規Embedをこの
Builder経由で作る際の標準ヘルパーとして提供する。

使用方法:
    import os
    import sys
    sys.path.insert(0, os.environ.get("AQUALIUM_SHARED_DIR", "/home/user1/𝓐𝒒𝒖𝒂𝒓𝒊𝒖𝒎/shared"))
    from embed_builder import build_embed, error_embed, success_embed, warning_embed, info_embed, admin_embed
"""
from __future__ import annotations

from datetime import datetime
from typing import Optional
from zoneinfo import ZoneInfo

import discord

JST = ZoneInfo("Asia/Tokyo")

# --- カラーパレット（Phase4設計書「UI統一案」準拠） ---
COLOR_GENERAL = 0x3B82F6   # 一般ユーザー向け操作（青）
COLOR_GAME = 0xF59E0B      # ゲーム/エンタメ（金）
COLOR_SUCCESS = 0x22C55E   # 成功/報酬（緑）
COLOR_WARNING = 0xEEAB08   # 警告（オレンジ）
COLOR_ERROR = 0xEF4444     # エラー/危険操作（赤）
COLOR_ADMIN = 0x2B2D31     # 運営専用（ダークグレー）

_KIND_COLORS = {
    "general": COLOR_GENERAL,
    "game": COLOR_GAME,
    "success": COLOR_SUCCESS,
    "warning": COLOR_WARNING,
    "error": COLOR_ERROR,
    "admin": COLOR_ADMIN,
    "info": COLOR_GENERAL,
}


def build_embed(
    title: str,
    description: Optional[str] = None,
    *,
    kind: str = "info",
    color: Optional[int] = None,
    footer: Optional[str] = None,
    timestamp: bool = True,
) -> discord.Embed:
    """統一ルールでEmbedを組み立てる。

    kind: "general"|"game"|"success"|"warning"|"error"|"admin"|"info" のいずれか。
    color を明示指定した場合は kind より優先する。
    """
    embed = discord.Embed(
        title=title,
        description=description,
        color=color if color is not None else _KIND_COLORS.get(kind, COLOR_GENERAL),
    )
    if footer:
        embed.set_footer(text=footer)
    if timestamp:
        embed.timestamp = datetime.now(JST)
    return embed


def error_embed(title: str, description: Optional[str] = None, **kwargs) -> discord.Embed:
    kwargs.setdefault("footer", "⚠️ エラー")
    return build_embed(title, description, kind="error", **kwargs)


def success_embed(title: str, description: Optional[str] = None, **kwargs) -> discord.Embed:
    return build_embed(title, description, kind="success", **kwargs)


def warning_embed(title: str, description: Optional[str] = None, **kwargs) -> discord.Embed:
    return build_embed(title, description, kind="warning", **kwargs)


def info_embed(title: str, description: Optional[str] = None, **kwargs) -> discord.Embed:
    return build_embed(title, description, kind="info", **kwargs)


def admin_embed(title: str, description: Optional[str] = None, **kwargs) -> discord.Embed:
    kwargs.setdefault("footer", "運営専用")
    return build_embed(title, description, kind="admin", **kwargs)


def game_embed(title: str, description: Optional[str] = None, **kwargs) -> discord.Embed:
    return build_embed(title, description, kind="game", **kwargs)
