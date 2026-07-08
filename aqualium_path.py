"""Aqualium共通: shared/ディレクトリの場所を解決するヘルパー。

このモジュール自体はshared/直下にあるため、他Botから最初にimportする際は
先に一度だけ bootstrap スニペット（本ファイルのDEFAULT_SHARED_DIRと同じ値を
フォールバックに持つ2〜3行）でsys.pathへ追加してからimportすること。

bootstrapスニペット（各Botの先頭に置く）:
    import os
    import sys as _sys
    _sys.path.insert(0, os.environ.get("AQUALIUM_SHARED_DIR", "/home/user1/𝓐𝒒𝒖𝒂𝒓𝒊𝒖𝒎/shared"))

bootstrap後にshared/の場所を再度参照したい場合（データパス組み立て等）は、
本モジュールのresolve_shared_dir()を使うことでハードコードの重複を避けられる。
"""
from __future__ import annotations

import os

DEFAULT_SHARED_DIR = "/home/user1/𝓐𝒒𝒖𝒂𝒓𝒊𝒖𝒎/shared"


def resolve_shared_dir() -> str:
    """AQUALIUM_SHARED_DIR環境変数があればそれを、無ければ現行の絶対パスを返す。"""
    return os.environ.get("AQUALIUM_SHARED_DIR", DEFAULT_SHARED_DIR)
