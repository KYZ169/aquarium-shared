"""
Aqualium 共通Config読み込みモジュール
全Python Botはこのモジュールを通じてguild_config.jsonを読み込む

環境変数 GUILD_CONFIG_PATH を設定すると読み込み先を切り替えられる
(複数テナントで同じコードを共有する際、テナントごとに別のguild_config.jsonを指す用途)。

使用方法:
    import os
    import sys
    sys.path.insert(0, os.environ.get("AQUALIUM_SHARED_DIR", "/home/user1/𝓐𝒒𝒖𝒂𝒓𝒊𝒖𝒎/shared"))
    from common.config_loader import get_guild_id, get_channel_id, is_feature_enabled
"""
from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from typing import Optional

LOGGER = logging.getLogger(__name__)

# GUILD_CONFIG_PATH を設定すると、複数テナント(顧客鯖)を同じコードから起動する際に
# テナントごとの guild_config.json を切り替えられる。未設定時は従来通りの単一ファイル。
_DEFAULT_CONFIG_PATH = Path(
    os.environ.get("GUILD_CONFIG_PATH")
    or (Path(__file__).parent.parent / "config" / "guild_config.json")
)

_config: dict = {}
_loaded: bool = False


def load_config(path: Optional[Path] = None) -> None:
    global _config, _loaded
    config_path = path or _DEFAULT_CONFIG_PATH
    if not config_path.exists():
        raise FileNotFoundError(
            f"guild_config.json が見つかりません: {config_path}\n"
            f"aquqalog で /server build-config を実行してください。"
        )
    with open(config_path, encoding="utf-8") as f:
        _config = json.load(f)
    _loaded = True
    LOGGER.info("guild_config.json を読み込みました: %s", config_path)


def _ensure_loaded() -> None:
    if not _loaded:
        try:
            load_config()
        except FileNotFoundError as e:
            LOGGER.error(str(e))
            raise


def _discord() -> dict:
    _ensure_loaded()
    return _config.get("discord", {})


# --- Guild ---

def get_guild_id() -> int:
    _ensure_loaded()
    raw = _config.get("guild", {}).get("id", "")
    if not raw or raw == "未設定":
        raise KeyError("guild.id が guild_config.json に設定されていません。")
    return int(raw)


# --- Channels ---

def get_channel_id(key: str) -> int:
    channels = _discord().get("channels", {})
    val = channels.get(key)
    if not val or val == "未設定":
        raise KeyError(
            f"チャンネルキー '{key}' が guild_config.json に設定されていません。\n"
            f"config_aliases.json に追加後、aquqalog で /server build-config を実行してください。"
        )
    return int(val)


def get_channel_id_or_none(key: str) -> Optional[int]:
    try:
        return get_channel_id(key)
    except (KeyError, ValueError):
        return None


def get_log_channel_id(key: str) -> int:
    return get_channel_id(f"log.{key}")


def get_report_channel_id(key: str) -> int:
    return get_channel_id(f"report.{key}")


# --- Roles ---

def get_role_id(key: str) -> int:
    roles = _discord().get("roles", {})
    val = roles.get(key)
    if not val or val == "未設定":
        raise KeyError(
            f"ロールキー '{key}' が guild_config.json に設定されていません。"
        )
    return int(val)


def get_role_id_or_none(key: str) -> Optional[int]:
    try:
        return get_role_id(key)
    except (KeyError, ValueError):
        return None


def get_role_ids(key: str) -> list[int]:
    """カンマ区切り、またはJSON配列で複数ロールIDを保持するキーを読む(get_category_idsと同型)。"""
    val = _discord().get("roles", {}).get(key, "")
    if not val or val == "未設定":
        return []
    if isinstance(val, list):
        return [int(v) for v in val if v and v != "未設定"]
    return [int(v.strip()) for v in str(val).split(",") if v.strip() and v.strip() != "未設定"]


# --- Categories ---

def get_category_id(key: str) -> int:
    categories = _discord().get("categories", {})
    val = categories.get(key)
    if not val or val == "未設定":
        raise KeyError(
            f"カテゴリキー '{key}' が guild_config.json に設定されていません。"
        )
    return int(val)


def get_category_ids(key: str) -> list[int]:
    val = _discord().get("categories", {}).get(key, "")
    if not val or val == "未設定":
        return []
    if isinstance(val, list):
        return [int(v) for v in val if v and v != "未設定"]
    return [int(v.strip()) for v in str(val).split(",") if v.strip() and v.strip() != "未設定"]


# --- Panels ---

def get_panel_channel_id(panel_key: str) -> int:
    panels = _discord().get("panels", {})
    panel = panels.get(panel_key, {})
    channel_key = panel.get("channel")
    if not channel_key:
        raise KeyError(f"パネル '{panel_key}' の channel が guild_config.json に定義されていません。")
    return get_channel_id(channel_key)


def get_panel_message_id(panel_key: str) -> Optional[int]:
    panels = _discord().get("panels", {})
    panel = panels.get(panel_key, {})
    msg_id = panel.get("message_id")
    return int(msg_id) if msg_id else None


def set_panel_message_id(panel_key: str, message_id: int, config_path: Optional[Path] = None) -> None:
    _ensure_loaded()
    config_path = config_path or _DEFAULT_CONFIG_PATH
    panels = _config.setdefault("discord", {}).setdefault("panels", {})
    if panel_key not in panels:
        panels[panel_key] = {}
    panels[panel_key]["message_id"] = str(message_id)
    with open(config_path, "w", encoding="utf-8") as f:
        json.dump(_config, f, ensure_ascii=False, indent=2)
    LOGGER.info("panel '%s' の message_id を %d に更新しました。", panel_key, message_id)


# --- Permissions ---

def get_permission_roles(command_key: str) -> list[str]:
    _ensure_loaded()
    return _config.get("permissions", {}).get(command_key, [])


def can_use_command(member, command_key: str) -> bool:
    """memberがcommand_keyで指定された権限を持つか確認する。

    権限チェックが設定されていない（空リスト）場合はTrueを返す（制限なし）。
    """
    allowed_role_keys = get_permission_roles(command_key)
    if not allowed_role_keys:
        return True

    allowed_role_ids: set[int] = set()
    for role_key in allowed_role_keys:
        role_id = get_role_id_or_none(role_key)
        if role_id:
            allowed_role_ids.add(role_id)
        else:
            LOGGER.warning("権限チェック: ロールキー '%s' が未定義です (command: %s)", role_key, command_key)

    member_role_ids = {role.id for role in member.roles}
    return bool(allowed_role_ids & member_role_ids)


# --- Roster ranks (昇格/降格ランクラダー) ---

def get_roster_rank_command_mode() -> str:
    """"separate"(ランクごとに個別コマンド、既定) または "unified"(1コマンド+選択式)。"""
    _ensure_loaded()
    return _config.get("roster_ranks", {}).get("command_mode", "separate")


def get_roster_rank_ladder() -> list[dict]:
    """昇格/降格ランクラダーの定義を返す(先頭が最上位)。設定が無ければ空リスト。
    roster_rank.py以外にも、同じランク段階を参照する複数Bot(hyoka_bot/vc_monitor_bot/
    discord-anon-bot/Shell等)がこの一箇所を共通の正とする(2026-08-07 中央集約)。

    各要素: {"name": str, "role_key": str, "promotion_reward_shell": int,
             "condition_note": str, "reverse_role_rules": bool,
             "cooldown_hours": float, "is_terminal": bool}
    role_key は discord.roles のキー(get_role_id経由で解決する想定)。
    condition_note は昇格/降格の目安を管理者向けに表示するだけの説明文で、Botは判定しない。
    cooldown_hours はこのランクでの評価/申請の再申請クールタイム(時間、0=なし)。
    is_terminal はこれ以上昇格しない終端ランクか(投票資格等の判定に使用)。
    段階数はサーバーのコンセプトに応じて可変(4段階固定ではない)。
    """
    _ensure_loaded()
    return list(_config.get("roster_ranks", {}).get("ladder", []))


def get_roster_rank_names() -> list[str]:
    """ランクラダーの名前だけを先頭(最上位)順に返す。"""
    return [entry["name"] for entry in get_roster_rank_ladder()]


def get_roster_rank_cooldown_hours(rank_name: str) -> float:
    """指定ランクの再申請クールタイム(時間)。ランクが見つからなければ0。"""
    for entry in get_roster_rank_ladder():
        if entry.get("name") == rank_name:
            return float(entry.get("cooldown_hours", 0) or 0)
    return 0.0


def get_roster_rank_terminal_names() -> set[str]:
    """終端ランク(これ以上昇格しない)の名前集合。"""
    return {entry["name"] for entry in get_roster_rank_ladder() if entry.get("is_terminal")}


def get_roster_rank_index(rank_name: str) -> int | None:
    """ランクラダー中でのindex(0=最上位)。見つからなければNone。
    「上位ランクほど小さいindex」という順序を使って、投票権のような
    階層依存ロジックを名前直書きなしに表現できる。
    """
    names = get_roster_rank_names()
    return names.index(rank_name) if rank_name in names else None


# --- Gender categories (性別ロール、可変長) ---

def get_gender_categories() -> list[dict]:
    """性別カテゴリの定義を返す。設定が無ければ空リスト。
    各要素: {"key": str, "label": str, "role_key": str}
    2カテゴリ(男性/女性)決め打ちだった複数Bot(discord-anon-bot/event_support/
    invite-keeper-bot等)がここを共通の正として参照する(2026-08-07 中央集約)。
    role_key は discord.roles のキー(get_role_id経由で解決する想定)。
    """
    _ensure_loaded()
    return list(_config.get("gender_categories", {}).get("categories", []))


def get_gender_category_role_ids() -> dict[str, int]:
    """{key: role_id} の辞書を返す(role_key未設定/未解決のキーは除外)。"""
    result: dict[str, int] = {}
    for entry in get_gender_categories():
        role_id = get_role_id_or_none(entry.get("role_key") or "")
        if role_id:
            result[entry["key"]] = role_id
    return result


def get_gender_category_labels() -> dict[str, str]:
    """{key: label} の辞書を返す。"""
    return {entry["key"]: entry.get("label", entry["key"]) for entry in get_gender_categories()}


# --- Features ---

def is_feature_enabled(feature_key: str) -> bool:
    _ensure_loaded()
    return bool(_config.get("features", {}).get(feature_key, False))


def should_show_web_buttons() -> bool:
    return is_feature_enabled("web_buttons")


def is_web_public() -> bool:
    return is_feature_enabled("web_public")


def is_event_panel_public() -> bool:
    return is_feature_enabled("event_public_panel")


# --- Web internal (internal only, never expose to Discord) ---

def _get_web_internal(key: str) -> str:
    _ensure_loaded()
    return _config.get("web_internal", {}).get(key, "")


def get_sea_slot_api_url() -> str:
    """内部APIのURL。Discord上に絶対に表示しないこと。"""
    return _get_web_internal("sea_slot_api")


# --- Reload ---

def reload_config(path: Optional[Path] = None) -> None:
    global _loaded
    _loaded = False
    load_config(path)
    LOGGER.info("guild_config.json を再読み込みしました。")


# --- 起動時に自動読み込み ---
try:
    load_config()
except FileNotFoundError:
    LOGGER.warning(
        "guild_config.json が見つかりません。"
        "aquqalog で /server build-config を実行してください。"
        "各機能はconfig読み込みまで動作しない場合があります。"
    )
