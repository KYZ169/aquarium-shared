# aquarium-shared

![tests](https://github.com/KYZ169/aquarium-shared/actions/workflows/tests.yml/badge.svg)

Discordコミュニティ運営システム「Aqualium」において、**複数のDiscord Bot(15個)が共通で利用する基盤モジュール集**です。

このリポジトリは、Aqualium全体を構成するリポジトリ群のうち、**外部に公開しても安全な「共通基盤」部分のみ**を切り出したものです。転職活動における提出物として、設計力・リファクタリング力・セキュリティ意識・CI整備の観点で参照いただくことを想定しています。

## 目的

複数のBotプロセスで同じロジック(DB接続処理・日付パース・起動処理・通知・Embed整形など)が重複実装されていた状態から、共通モジュールとして1箇所に集約したものです。各Botは自身の`sys.path`にこのリポジトリの場所を挿入し、直接importして利用します。

```python
import os
import sys
sys.path.insert(0, os.environ.get("AQUALIUM_SHARED_DIR", "/path/to/aquarium-shared"))
from db_utility import open_sqlite
from jst_datetime import JST, parse_date_flexible_jst
```

`AQUALIUM_SHARED_DIR`環境変数でこのリポジトリの配置場所を上書きできるようにしており、未設定時は既定パスにフォールバックします(詳細は下記「絶対パスimportからの移行」を参照)。

このリポジトリ単体はアプリケーションではなく、あくまで**各Botの実行環境の一部として配置されるライブラリ集**です。

## Aqualium全体における位置づけ

Aqualiumは、スロット・トランプ等のミニゲーム、イベント運営、VC(ボイスチャンネル)活動集計、評価システムなど、役割ごとに分割された15個のDiscord Botで構成される運営システムです。各Botは独立したリポジトリ・独立したsystemdサービスとして稼働していますが、以下のような横断的関心事(cross-cutting concerns)は本リポジトリに集約しています。

- Bot起動時の共通処理(`.env`読込・トークン取得・起動/停止通知)
- SQLite/aiosqlite接続の安全な扱い(WALモード・busy_timeout・トランザクション)
- 日付パースの共通ロジック(JST・複数フォーマット対応)
- Discord Embedの見た目の統一
- 運営向け通知・ハートビート・日次サマリ
- ギルド設定(チャンネルID・ロールIDなど)の抽象化
- 通貨(shell)を扱うウォレット基盤の一部

「1つの巨大なBot」ではなく「役割ごとに分割された複数Bot + 共通基盤」という構成を取ることで、個々のBotの責務を小さく保ちながら、重複実装と設定の分散を防ぐ設計を意図しています。

## なぜBot本体ではなく、この共通基盤のみを公開しているか

Aqualiumを構成する各Bot本体のリポジトリは、あえて非公開(private)のまま維持しています。理由は以下の通りです。

1. **本番Discordサーバー固有の情報を含むため** — チャンネルID・ロールID・Guild IDなど、実際に運用中のコミュニティの構造情報が含まれます。
2. **Web連携・運営情報を含むため** — 内部管理用のAPI連携先や、公開していない運営フローに関する実装が含まれます。
3. **機密情報保護のため** — ゲーム機能(スロット等)の内部ペイアウト設定など、利用者に非公開の運用値を扱う箇所があります。
4. **提出用には、設計・実装力を示すのに十分な共通基盤のみで足りると判断したため** — DB接続の安全設計、設定の抽象化、CI構成など、エンジニアリング上の工夫はこのリポジトリだけでも十分に伝わる内容です。

そのため、本リポジトリは**実運用値を一切含まない状態**まで監査した上で公開しています(詳細は下記「セキュリティ方針」を参照)。

## 提供モジュール一覧

| ファイル | 役割 |
|---|---|
| `bot_base.py` | 起動ボイラープレート(`.env`読込・トークン取得・on_ready共通処理・ハートビート配線) |
| `db_utility.py` | SQLite/aiosqlite接続の共通化(WALモード・busy_timeout・トランザクション管理) |
| `wallet_base.py` | 通貨(shell)を扱う複数Bot間の共通ウォレット基盤(下記参照) |
| `jst_datetime.py` | JST日付パースの共通化(複数Botに重複していた柔軟なパーサ3種を集約) |
| `embed_builder.py` | Discord Embedの色・Footer・Timestampを統一するBuilder |
| `management_log_aq.py` | 起動/停止/エラー通知・ハートビート・日次稼働サマリの共通ロジック |
| `common/config_loader.py` | ギルド設定(チャンネル名・ロール名等)の読み込み・キー解決 |
| `aqualium_path.py` | `AQUALIUM_SHARED_DIR`環境変数経由で本リポジトリ自身の配置場所を解決するヘルパー(下記参照) |
| `config/config_aliases.json` | チャンネル/ロールの日本語エイリアス名の対応表(実IDは含まない) |
| `requirements-base.txt` | 全Bot共通の基本パッケージ一覧 |

## config管理

各Botはチャンネルやロールを直接IDでハードコードするのではなく、`common/config_loader.py`経由で論理キー(例: `"log.system"`, `"panel.admin"`)から実IDを引く設計にしています。

- `config/guild_config.json`(**git管理対象外**): 実際のGuild ID・チャンネルID・ロールIDを保持する、環境ごとの実体ファイル。**直接編集はせず**、サーバー管理用Bot(`/server 設定生成`コマンド)がサーバーを走査して自動生成する運用にしています(`features`・`web_internal`セクションのみ手動管理)
- `config/config_aliases.json`(git管理対象): チャンネル/ロールの「日本語表示名」と論理キーの対応表。実IDを含まないため公開可能
- `config/guild_config.example.json`: `guild_config.json`のプレースホルダー版テンプレート

この分離により、実IDを持つファイルを一切コミットせずに、設定のキー構造・命名規則だけをコード/リポジトリ上で共有できます。未設定のキーは`"未設定"`という文字列で明示され、`get_channel_id()`等は未設定キーを検出すると例外を送出するため、設定漏れが実行時に早期発見できる設計です。

新しい設定項目が必要になったら、コードにIDを直書きするのではなく (1) `config_aliases.json`に論理キーを追加 (2) サーバー管理用Botで設定生成コマンドを実行してIDを解決 (3) `config_loader.py`の`get_*`関数経由で参照、という順で追加します。別サーバーへ展開する際も、`config_aliases.json`はそのまま使い回し、設定生成コマンドをその環境で実行して`guild_config.json`だけを作り直せば移植できます。

## 絶対パスimportからの移行

各Botは起動時に`sys.path.insert()`で本リポジトリの場所を追加してからimportします。従来はこの場所をコード中に絶対パスとしてハードコードしていましたが、`AQUALIUM_SHARED_DIR`環境変数で上書きできる方式に移行を進めています。

```python
import os
import sys
sys.path.insert(0, os.environ.get("AQUALIUM_SHARED_DIR", "<既定パス>"))
```

`aqualium_path.py`の`resolve_shared_dir()`は、bootstrap後にもう一度shared/自身の場所を参照したい箇所(データパス組み立て等)向けに同じ解決ロジックを提供します。環境変数が未設定の場合は既定パスにフォールバックするため、既存Bot側の挙動は変更せずに導入できる設計です。Bot側の`sys.path.insert()`呼び出し自体は、importより前に実行する必要があるというPythonの制約上インラインのまま残しています。

現時点ではsleep_move_botを皮切りに移行を開始した段階で、全Bot完了はしていません(下記「今後の改善予定」を参照)。

## wallet_base.py の役割

スロット・トランプなど、複数のゲーム系Botが同じ通貨(shell)残高を共有するための基盤モジュールです。

- SQLite接続の初期化(WALモード・`busy_timeout`を短めに設定し、イベントループを長時間ブロックしないよう配慮)
- `database is locked`発生時の指数バックオフ付きリトライ(`_with_retry`)
- 残高照会・ランキング取得など、Bot間で完全に共通な「読み取り系API」の提供
- DBトリガーで自動生成される台帳行(`balance_ledger`)に対して、後から発生源(`source`)やメモ(`note`)をタグ付けする仕組み(`_tag_latest_ledger`)

各Botは、この基盤の上に自身固有のテーブル初期化処理・書き込み関数のみを実装する設計とすることで、「残高の整合性を保証する共通ロジック」と「ゲーム固有のルール」を分離しています。

## セキュリティ方針

公開前に、以下の項目を対象に監査を実施しています。

- Discord Token / Webhook URL / APIキー / パスワード: 含まれていないことを確認
- 本番Guild ID / ロールID / チャンネルID: 実IDを含むファイル(`config/guild_config.json`)は`.gitignore`で除外し、実IDを一切含まないテンプレート(`*.example.json`)のみを公開
- `slot_settings.json`(ゲームの内部ペイアウト設定): 同様に`.gitignore`で除外
- 実DBファイル(`.db`/`.sqlite`等): リポジトリに含めない運用
- 本番運営に関わるWeb URL・IP直指定URL: コード上に含めない

`.gitignore`には、実サーバー固有の設定ファイルおよび`.env`系ファイルを明示的に除外対象として記載しています。

## exampleファイル運用

実IDを持つ設定ファイルの代わりに、値を`"未設定"`やプレースホルダーで埋めたテンプレートファイルを用意しています。

- `config/guild_config.example.json` → コピーして `config/guild_config.json` として使用
- `slot_settings.example.json` → コピーして `slot_settings.json` として使用

```bash
cp config/guild_config.example.json config/guild_config.json
cp slot_settings.example.json slot_settings.json
# その後、各ファイルを実環境の値に書き換える
```

キー構造は実ファイルと完全に一致させているため、「どんな設定項目が存在するか」はこのリポジトリだけで把握できますが、実際の値(Guild ID等)はexampleファイルには一切含まれません。

## CI構成

`.github/workflows/tests.yml` で、pushおよびPull Request時に以下を自動実行しています。

1. `py_compile` — 全Pythonファイルの構文チェック
2. `pyflakes` — 未定義名・未使用importなどの静的解析
3. `scripts/verify.sh` によるモジュール単体importチェック — discord.py等の外部依存が無い環境でも、標準ライブラリのみのモジュールが単体でimportできることを確認

このリポジトリは「単体で動くアプリケーション」ではなく「複数Botが絶対パス経由でimportするライブラリ集」という性質上、pytestによる結合テストは各Bot側のリポジトリで実施する設計とし、本リポジトリのCIはあくまで**静的解析とimport可否の検証**に範囲を絞っています。secretや本番`.env`は一切使用しません。

ローカルでも同じ検証を実行できます。

```bash
bash scripts/verify.sh
```

## private Botリポジトリとの関係

Aqualiumを構成する各Bot(15個)は、それぞれ個別のprivateリポジトリとして管理されています。各Botは起動時に本リポジトリの絶対パスを`sys.path`へ追加し、ここに置かれたモジュールを直接importして利用します。**本リポジトリへの変更は、利用している全Botの挙動に影響するため、変更時は影響範囲の確認を伴います。**

Bot側のリポジトリでは、CIから本リポジトリをcloneして所定のパスに配置するステップを追加することで、共通基盤に依存した状態のままCI上でのテストを成立させています。

## 今後の改善予定

- 絶対パスimportの`AQUALIUM_SHARED_DIR`環境変数方式への移行(着手済み、sleep_move_botのみ完了・残りのBotへ順次展開)、将来的にはパッケージ化(`pip install -e`等)も検討
- `common/config_loader.py`の全Botへの結線完了(現状、一部Botでは未結線のキーが残っている)
- `wallet_base.py`の書き込み系APIの共通化範囲の拡大
- Bot側リポジトリのCIとの統合テスト(本リポジトリを実際にcloneした状態での結合テスト)
