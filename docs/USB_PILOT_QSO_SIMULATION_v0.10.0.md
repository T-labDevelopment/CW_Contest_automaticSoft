# USB直結パイロット v0.10.0 — 模擬QSOとDeepCW評価

## 実装範囲

- IC-7300を基準に、USB Audio受信・USB CI-V `19 00`機種照合/`03`周波数/`04`モード監視と既存ログ処理を維持。
- **模擬QSO**（GUI「模擬QSOを試す」）を追加。既存の `CandidateTracker` → `evaluate_candidates`（同一バンド既交信局除外）→ `Session`（CQ/応答/交換NR/TU）をオフラインで接続する。
- 複数呼出局のうち交信可能な1局だけを選択し、`TX_PLAN`（送信予定文）・`RX_SIM`（模擬受信）・`CHECK` を履歴表示する。
- コンテスト期間、CW周波数範囲、コールサイン、送受信NRを検証する。開催期間外でも練習するため、**テスト時刻は開催期間内の仮想時刻**を使用する。無線機の実周波数/実時刻と混同しないこと。
- 模擬QSOの `QSO` はプレビューオブジェクトのみ。**実RF送信、SQLiteへの交信追記、CSV、zLog/CTESTWIN書出しは実行しない。** 交信済み照合用に空のSQLite DBが初期化されることはある。
- オプションで DeepCW公式Python例を外部プロセスとして呼び出す `decode-deepcw` コマンドを追加。モデル・Python環境の自動取得はしない。出力は受信候補のみであり自動ログ確定・自動送信には接続しない。

## GUIでの模擬運用

1. USB直結対応のIC-7300またはIC-705を選択し「USB直結設定を適用」。自局呼出符号、交換ナンバー、コンテスト開始/終了を入力して「設定保存」。
2. 「模擬QSOを試す（無線機へ送信しない）」を押す。
3. 受信した呼出（例: `JA2BBB JR1XYZ`）と交換NR（例: `5NN 10M`）を入力して「模擬QSO実行」。
4. 交信済みなら除外し、未交信の1局とのCQ→NR交換→TUを表示する。模擬時刻・仮想周波数であることに注意。
5. 自動送信や実QSOのログ記録ができたわけではない。送信権限は従来どおり無効。

## DeepCW オフライン試験（追加インストールが必要）

DeepCW公式の `e04/deepcw-engine` は2026-12-01参照時点でMITライセンス。`model.onnx` と同梱メタデータ、`examples/python/decode_morse.py` を**同一の上流版**から用意する。Python例は `numpy>=1.24` と `onnxruntime>=1.17` を要求する。インストールする場合はユーザー環境でバージョンを固定し、モデルとメタデータも一緒に固定する。現行配布EXEに依存DLL・モデルは同梱されない。

```powershell
py -3.13 -m venv .deepcw-venv
.\.deepcw-venv\Scripts\python.exe -m pip install -r <DeepCWの examples/python/requirements.txt>
.\.deepcw-venv\Scripts\python.exe -m cwcontest decode-deepcw --python .\.deepcw-venv\Scripts\python.exe --script C:\DeepCW\examples\python\decode_morse.py --model C:\DeepCW\model.onnx --metadata C:\DeepCW\model.onnx.json --wav C:\Audio\test.wav
```

※2行目の `<...>` はDeepCW上流のrequirements.txt実ファイルのパスに置換する。`cwcontest` を実行するには本リポジトリをvenvに `pip install -e .` で導入すること。DeepCWは**WAV評価のみ**であり、ライブ入力の深層学習復号、複数局分離、CW自動送信は未実装。

根拠：<https://github.com/e04/deepcw-engine>（README、LICENSE、examples/python/decode_morse.py、requirements.txt）。

## 完成までの残作業（未実施）

- 実機IC-7300のUSB CI-V、USB Audio同時取り込みの回帰試験。
- DeepCWをライブ受信データへ安全に結線し、誤認識やパイルアップから1局選択の性能評価。
- CI-V `17h` の送信完了判定（コマンドACKとオンエア完了は異なる）、フェイルセーフ、送信中の自己音声の遮断、再送・ABORT試験。
- 実交信確定後のSQLiteと外部ロガー連携、重複書込み防止、JARL規約上の自動局参加の確認。
- Windows単独実行EXEの新バージョンビルド・実機検証（今版のローカル環境はLinux）。

## 検証

`PYTHONPATH=src python -m unittest discover -s tests -q`

既存99件に追加したモック・模擬QSO試験14件（合計113件）を実行。GUIの描画試験はLinux/Xvfbを用いる。実無線機と電波を使用した検証は行わない。
