# JARL CW AutoContest Rev.A / v0.15.0 (USB直結・RUN / S&P模擬QSO)

## v0.15.0: IC-705 USB受信・CW復号の実機検証

IC-705のUSB Audio/CIVを使って、無線機の周波数・モード・Sメーター・CWピッチ・キーイング速度・相対RF設定・BK-IN・TX状態を**読み取りのみで**確認し、単一トーンCW復号、WAV録音、JSONL診断ログの保存を行います。コンテスト設定・自局コールサイン入力は不要です。

- 通常GUIの「**IC-705受信実機検証**」ボタンで専用画面を開く
- Pythonソース版：`powershell -File .\\scripts\\run_from_source_windows.ps1 -IC705Pilot`
- Windows onedir EXE：`ICOM_CW_AutoContest.exe --ic705-receive` でも直接起動可能
- Windows 11用ICOM公式USBドライバーv1.91（2026-11-27公開）が現行
- USB CI-Vは **IC-705 Serial Port A (CI-V)**、初期アドレス **A4h**。USB録音デバイスは別指定
- 16kHzが開けない音声デバイスには48kHz受信→16kHz FIR変換で対応
- 受信結果：`%LOCALAPPDATA%\\JARL_CW_AutoContest\\ic705_receive\\`
- 開発用途の自己署名スクリプト：`scripts/sign_local_development_windows.ps1`（**公開CA証明書ではなく、Apex OneやSmartScreenの回避保証なし**）
- **実機IC-705の受信・DeepCW実モデル・Apex One評価・Windows新ビルドは、成功を確認するまで未検証扱い**。実機RF送信禁止

[IC-705の接続・検証手順](docs/IC705_RECEIVE_PILOT_v0.15.0.md)を参照してください。既存のRUN/S&P模擬QSOとライセンス・SignPath申請準備は継承しています。


## Code signing policy（無料コード署名の申請準備中）

現行のWindows配布物は**未署名**です。プロジェクト本体のMITライセンスを明示しましたが、SignPath Foundationへの無料申請は準備段階であり、承認・発行・実署名はまだ行われていません。

- [Code signing policy / コード署名ポリシー](docs/CODE_SIGNING_POLICY.md)（草案）
- [SignPath Foundation申請チェックリスト](docs/SIGNPATH_FOUNDATION_APPLICATION_CHECKLIST_2026-12-01.md)（不足事項・申請文案）
- [第三者ライセンス一次監査](docs/THIRD_PARTY_LICENSE_PRELIMINARY_AUDIT_2026-12-01.md)（パッケージ公開情報・配布ZIP照合は未完了）
- [SignPath Foundation申請ページ](https://signpath.org/apply)
- **ライセンス：MIT（Copyright (c) 2026 T-labDevelopment）**。ルートの[LICENSE](LICENSE)に正式条文を掲載。第三者ライブラリやモデルは各配布元のライセンスに従います。
- SignPath署名が実施されても、SmartScreenやApex Oneによる警告が確実に消えるとは限りません。


**IC-7300（初代）を第一基準機として維持し、ICOM USB/BT(SPP) CI-V対応機種の読取を追加したWindows CWコンテスト交信試作**。

**Windowsコード署名（v0.14.0後付け配布工程）：** Windows証明書ストア内の信頼されたコード署名証明書を使い、`scripts/sign_windows_release.ps1`でオンディア実行ファイルのAuthenticode署名・RFC3161タイムスタンプ・厳格な署名検証を実行可能にした。`scripts/verify_signed_release_windows.ps1`で署名と配布ファイルのSHA-256を再確認する。**署名証明書未提供のため、署名済みEXE自体はまだ生成していない**。未署名のGitHub Actions成果物は引き続き`code_signed=false`。詳細は[`docs/WINDOWS_AUTHENTICODE_SIGNING.md`](docs/WINDOWS_AUTHENTICODE_SIGNING.md)。

**v0.13.1 配布改善：** Windows検証向けの配布を自己展開EXE単体から、PyInstaller --onedir --noupx の通常フォルダー版へ変更。追加でPython 3.13ソース起動手順を用意。セキュリティソフトによる検出回避や検出安全性は保証せず、Trend Micro Apex Oneでの実機評価は未実施。詳細は [`docs/WINDOWS_STANDARD_VALIDATION_v0.13.1.md`](docs/WINDOWS_STANDARD_VALIDATION_v0.13.1.md)。受信・交信ロジックはv0.13.0のまま。

**v0.14.0追加：** GUIに運用地JCC/JCG/区番号・実送信出力(W)欄を追加。ALL JAは地域+電力、全市全郡は市郡区+電力から送信NRを自動生成し、CW定型の送信RSTは`599`固定とする（受信時の`5NN`は認識）。従来の手動NR入力、設定保存、SQLite外部ログ、送信禁止は維持。詳細は [`docs/CONTEST_NUMBER_GENERATOR_v0.14.0.md`](docs/CONTEST_NUMBER_GENERATOR_v0.14.0.md)。

現在の達成範囲：
- IC-7300 CI-Vのフレーム構築と模擬応答付き読取（周波数、CWモード、BK-IN、TX状態）、最大30文字のCWメッセージ送信コマンド、FFh中止コマンド。
- USB Audio入力をPCM WAVに録音する機能（実機未検証）。単一局のCW音をWAVから復号する実験的デコーダー。
- オペレーター承認付きのQSO状態機械（送受信のソフトウェア結線なし、手順のユニットテストのみ）。
- 既存のALL JA/全市全郡ログ集計、JARL R2.1ドラフト、Excel確認用CSV。**既存コアは維持**。

**v0.13.0追加：** USB音声と同一のDeepCWワーカーに16kHzモノラルPCM WAVを入力してS&P受信状態を再現する録音リプレイCLI/GUI、JSONLの逐次受信診断ログ、EOFフラッシュ/最終断片取得を実装。時刻付きでCQ候補・自局コール指名・模擬送信操作・状態遷移を追跡する。音声やRFは送信せず、QSO実ログも記録しない。**本物のONNXモデルとIC-7300実機による精度・遅延試験は未実施**。詳細は [`docs/DEEPCW_SP_REPLAY_DIAGNOSTICS_v0.13.0.md`](docs/DEEPCW_SP_REPLAY_DIAGNOSTICS_v0.13.0.md)。

**v0.12.0追加：** USB受信音声を外部PythonのDeepCW標準ONNXモデルで常時解析し、逐次確定文字列をS&P模擬交信状態へ渡す試験実装。DeepCWモデル/ランタイムはユーザーが外部Python環境に準備（EXEに非同梱）。GUIでPython/公式サンプル/ONNX/JSONを指定し、CQ局認識、自局コール指名、受信ナンバー、TUを画面表示。送信操作は模擬テキストだけであり、**実機RF送信・実QSOログ確定・実機DeepCW認識精度は未実装/未検証**。詳細は [`docs/DEEPCW_SP_LIVE_PILOT_v0.12.0.md`](docs/DEEPCW_SP_LIVE_PILOT_v0.12.0.md)。

**v0.11.0追加：** GUIでコンテスト運用を「RUN（自局CQ）」または「S&P（他局CQへ応答）」から選択・保存できる。S&P模擬QSOでは、他局CQの特定、交信済み除外、自局コールの呼出予定、**相手から自局コールの指定応答を受信するまで交信を進めない制御**、受信NR、自局NR、TUまでを別状態で検証する。無応答・他局指定・未確定NR・TUなしではQSO未成立でログにも記録しない。**実RF送信・DeepCWライブ統合・自動QSOは引き続き未実装。** 詳細は [S&P仕様](docs/SEARCH_AND_POUNCE_PILOT_v0.11.0.md)。

**v0.10.0追加：** USB直結の**完全オフライン模擬QSO**（受信した複数呼出から未交信の1局選択→CQ→コンテストナンバー交換→TU予定文を表示、ログ非保存）をGUIへ追加。オプションで公式DeepCW Python例を外部実行するWAV復号CLIを追加。実機RF送信、DeepCWライブ復号、自動QSO、外部ロガーへの自動登録は**未完成・無効**。詳細は[`docs/USB_PILOT_QSO_SIMULATION_v0.10.0.md`](docs/USB_PILOT_QSO_SIMULATION_v0.10.0.md)。

**v0.9.1変更：** USB直結パイロットを最優先とし、外部ハードウェアの設計を保留。GUIに「USB直結設定を適用」を追加して USB CI-V・USB Audio・CI-V 17h を選択する。公式資料上17h未確認の機種では設定適用を拒否。接続/送信は実行せず、引き続きRF送信禁止。現時点ではソフトウェア設定/受信試作であり、**パイロット版の自動交信は未完成**。詳細は [`docs/USB_DIRECT_PILOT_v0.9.1.md`](docs/USB_DIRECT_PILOT_v0.9.1.md)。

**v0.9.0追加：** 外部ロギング対象としてCTESTWIN / zLog令和版を選択可能にし、交信成立を手動確認したQSOを内部SQLiteへ保存した後、CTESTWIN公式TXTインポート形式（JST）またはzLog向けADIFインポート形式（UTC）の全件スナップショットへ原子的に出力。保存したログの手動再出力、外部出力失敗時の内部記録維持、既存設定ファイルとの互換性を追加。**外部アプリへのリアルタイム登録は未実装・未検証**。詳細は [`docs/EXTERNAL_CONTEST_LOGGING.md`](docs/EXTERNAL_CONTEST_LOGGING.md)。架空QSOの取り込み試験用に [`examples/ctestwin_import_demo.txt`](examples/ctestwin_import_demo.txt) と [`examples/zlog_import_demo.adi`](examples/zlog_import_demo.adi) を同梱。

**v0.8.0追加：** 周波数・モード情報源をCI-Vと手動固定から選択できるようにし、アナログAF→PC録音入力、手動周波数の起動時再確認、バンド別交信済み局照合、USB KEY用COM設定を追加。USB KEY出力と自動RF送信は未実装・無効。詳細は [`docs/ANALOG_IO_IMPLEMENTATION_v0.8.0.md`](docs/ANALOG_IO_IMPLEMENTATION_v0.8.0.md)。

**v0.7.0追加：** 接続設定にICOM機種選択、機種対応のUSB/Bluetooth SPPラジオボタン、CI-Vアドレス変更時の入力欄、手動「無線機確認」ボタンを実装。CI-V `19 00`のID応答が選択機種と一致するまで`03`/`04`を実行しない。機種表は[`docs/ICOM_MODELS_CIV_IDENTIFICATION_2026-11-05.md`](docs/ICOM_MODELS_CIV_IDENTIFICATION_2026-11-05.md)。Wi-Fiによる無線機接続・PCネットワーク変更は実装しない。CW送信禁止を維持。Bluetooth音声や全機種での17h送信は未検証。

**v0.6.0追加：** Windows GUIにUSB Audio入力の録音デバイス選択、CW音程設定、8秒窓/4秒周期の単一音程ライブ復号、WAVファイル試験、受信候補局一覧（別ウィンドウ内）を実装。候補局は運用周波数・CWモード・交信済み局リストと照合して表示。候補局のダブルクリックで手動ログ入力へ転記する。DeepCW・自動交信・自動ログ確定・自動RF送信は**未実装**であり、受信内容はオペレーターが確認する。Windows EXEビルド用のGitHub Actionsワークフローを追加。詳細は [`docs/WINDOWS_BUILD_v0.6.0.md`](docs/WINDOWS_BUILD_v0.6.0.md)。

**v0.5.0追加：** 内部SQLiteによる交信済み局リスト、開催期間（JST）の指定、CI-Vで現在周波数とモードを約1秒間隔で読取、表示バンドの切替・モード確認、バンド別既交信除外候補判定を実装。GUIの自動局選択はライブCW復号に未接続。送信禁止は維持。詳細は [`docs/CI_V_WORKED_LIST.md`](docs/CI_V_WORKED_LIST.md)。

**v0.4.0 Windowsデスクトップ版：** `tkinter`/`ttk`で自局コールサイン・送信ナンバー・コンテスト・バンドの設定画面と、別ウィンドウの交信ログ自動更新画面を実装。GUIはデフォルト送信禁止。IC-7300の実USB受信・CW送信・DeepCW・自動交信とはまだ連動していない。Windows用EXEの作成手順と使用方法は[`docs/WINDOWS_DESKTOP.md`](docs/WINDOWS_DESKTOP.md)。

**v0.3.1仕様追補（実行コードは0.3.0のまま）**：パイルアップでは全局の同時受信・復号を必須とせず、交信可能な1局の選択・追跡・再送要求を優先。DeepCW公開エンジンを第一評価候補とする。現段階では仕様のみで、実装・実機検証は未実施。詳細は[`docs/PILEUP_SELECTION_DESIGN.md`](docs/PILEUP_SELECTION_DESIGN.md)。

**v0.3.2先行事例レビュー（設計のみ）**：DeepCW、DitStorm、Kvasha、zLog/cwListener、Morse Runner、CWSDを調査。自動交信とマクロ操作の差を明示し、自局宛て判定・選局固定・未確定番号送信拒否・帯域占有時のCQ抑制を要求事項に追加。詳細は[`docs/PRECEDENTS_AUTOMATED_CW_2026-11-05.md`](docs/PRECEDENTS_AUTOMATED_CW_2026-11-05.md)。

**未実装**：外部ロガーへの直接リアルタイムQSO登録、DeepCW連携とライブCW連動交信、多数局・QRM・QSBの確実な復号、完成QSOの自動ログ追記、zLogへのライブ同期、JARL提出サイトへの自動提出、実機USB接続とRF送出実証。JARLで自律ロボット局が参加可能かどうかも未確認。送信機能はデフォルト無効。

## Windows画面の起動

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[radio,audio]"
.\.venv\Scripts\python.exe -m cwcontest desktop
```

Windowsで単独実行EXEをビルドするには `powershell -ExecutionPolicy Bypass -File .\scripts\build_windows.ps1` を実行。生成物は `dist\ICOM_CW_AutoContest\ICOM_CW_AutoContest.exe`（フォルダー全体を配布）（**ビルドがWindowsで成功した場合のみ**）。この環境ではWindows実行ファイルの生成・検証は未実施。

## 動作環境

Python 3.13.5でテスト（標準ライブラリのテスト部分）。実機機能はWindowsのIC-7300用USBドライバーと次のオプションを使用します。

- `pyserial==3.5`（CI-V仮想COM）
- `sounddevice==0.5.6`（USB Audio）
- Python `>=3.11`、テストで使用した開発環境は3.13.5

```powershell
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[radio,audio]"
python -m cwcontest radio-check --port COM4
python -m cwcontest audio-devices
python -m cwcontest audio-record --device 3 --seconds 10 --out rx.wav
python -m cwcontest decode-wav --wav rx.wav --tone 700
```

**COM4、device 3は例であり自動検出値ではありません。** 接続前に公式USBドライバーを導入してください。送信コマンドの確認・送信停止・実機手順は[`docs/IC7300_INTEGRATION.md`](docs/IC7300_INTEGRATION.md)参照。

既存のログ機能は従来どおり：

```bash
PYTHONPATH=src python -m cwcontest audit --config examples/allja2026_demo.json --csv examples/allja2026_demo.csv
PYTHONPATH=src python -m unittest discover -s tests -v
PYTHONPATH=src python -m cwcontest export --config examples/allja2026_demo.json --csv examples/allja2026_demo.csv --out output --confirm
```

提出ファイル生成は利用者の確認のうえでのみ実行。サンプルは架空QSO/架空個人情報なので実提出不可。JARL R2.1ファイルの実受理は未確認。

## 関連資料

- [`docs/CI_V_WORKED_LIST.md`](docs/CI_V_WORKED_LIST.md) – CI-V周波数・モード受信、SQLite交信済み除外、テスト対象
- [`docs/WINDOWS_DESKTOP.md`](docs/WINDOWS_DESKTOP.md) – Windows単独EXE、設定画面、別ウィンドウログ、保存場所と検証状態
- [`SPEC.md`](SPEC.md) – 全体仕様（既存のv0.2.0基本方針を維持し、v0.3.0追補あり）
- [`docs/USB_IO_DESIGN.md`](docs/USB_IO_DESIGN.md) – 初期USB分離設計
- [`docs/IC7300_INTEGRATION.md`](docs/IC7300_INTEGRATION.md) – IC-7300具体的な接続・安全・コマンド仕様
- [`docs/PILEUP_SELECTION_DESIGN.md`](docs/PILEUP_SELECTION_DESIGN.md) – DeepCW調査、1局選択型パイルアップ処理・検証項目
- [`docs/PRECEDENTS_AUTOMATED_CW_2026-11-05.md`](docs/PRECEDENTS_AUTOMATED_CW_2026-11-05.md) – 国内外先行例の実際の自動化範囲・採用する設計要件
- [`profiles/ic7300_usb.json`](profiles/ic7300_usb.json) – 実行用の送信禁止プロファイル
- [`profiles/ic7300_usb_draft.json`](profiles/ic7300_usb_draft.json) – v0.2.0以前の資料（削除せず保持）

ソース変更は作業ブランチでGit管理し、mainへの統合は明示的な承認を必要とします。
