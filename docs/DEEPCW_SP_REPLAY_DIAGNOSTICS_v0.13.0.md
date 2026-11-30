# v0.13.0 DeepCW S&P 録音リプレイ／時刻付き受信診断

対象: ICOM CW AutoContest Windowsパイロット。IC-7300 USB Audio/CI-Vを第1基準とし、**RF送信コードは追加していません**。CTESTWIN/zLogへの実QSO登録も行いません。

## 実装対象と範囲

- 16,000Hz、モノラル、16bit PCMのWAVを、v0.12.0と同じ `DeepCWLiveClient` / `scripts/deepcw_stream_worker.py` に **1倍速** で投入する。
- 常駐するDeepCWの標準ONNXモデルを一度ロードし、受信PCMをFIR（16k→3.2kHz）で変換して、推論断片からS&P状態を更新する。常駐モデルを実際に検証した結果ではない。
- 音声入力と模擬交信の状態を `diagnostics/*.jsonl` に時刻付きで記録する。`session_start`, `decoder_ready`, `rx_text`, `sp_transition`, `simulated_tx_button`, `decoder_error`, `session_end` 等。
- CSVや音声そのものは既定で書き出さない。ログには実際のコールサイン、受信文字が含まれる可能性があるため、共有前に確認する。
- 元のWAVが記録された電波の終わった時刻は自動では分からないため、ログ内の `elapsed_s` は **アプリが復号結果を受信した経過時刻**、`source_s` は **WAVの再生位置**、`decoded_audio_s` は **ワーカーが解析を完了した音声位置**。**これだけで実RFの受信終了からの正確な復号遅延を測定したとは表記しない**。事後に信号区間の正解時刻を記録して比較する。
- モデルやONNX Runtimeは現行EXEに同梱せず、v0.12.0と同じ外部Python / DeepCW公式Python例/ONNX/JSONを用いる。
- DeepCWワーカーにEOF時 `flush` を追加し、最終部分ウィンドウの文字を取得して `flushed` を通知する。ログ記録の途中終了を区別する。

## GUIの操作

1. S&Pモード、自局コール、送信ナンバー、コンテスト、バンドを設定して保存する。
2. DeepCW用Python、公式 `decode_morse.py`、`model.onnx`、`model.onnx.json` を指定する。
3. 録音WAVを指定して **「録音WAVをリプレイ検証」** を実行する。無線機やCI-Vは不要。GUIライブ受信は事前に停止する。
4. 模擬送信イベントが必要なら「模擬送信ボタンの時刻（秒）」に `8, 21` のようにWAV上の昇順時刻を入力する。これはオペレーターが送ったつもりの**状態遷移のみ**であり、音声や無線機へ送信しない。CQ確認前の操作は無効なので、DeepCWの確定遅延を含め十分な時刻を選ぶ。
5. 結果表示と `diagnostics/sp_replay_*.jsonl` を確認する。CTESTWIN/zLogや内部QSO履歴には記録しない。

### CLI例（Python 3.13 / インストール済み開発環境）

```powershell
.\.venv\Scripts\python.exe scripts/replay_sp_wav.py `
  --wav C:\CW\test_16k_mono_pcm.wav `
  --python C:\DeepCW\.venv\Scripts\python.exe `
  --decoder C:\DeepCW\deepcw-engine\examples\python\decode_morse.py `
  --model C:\DeepCW\deepcw-engine\model.onnx `
  --metadata C:\DeepCW\deepcw-engine\model.onnx.json `
  --my-call JA1AAA --my-nr 11M --band 7 `
  --press-at 8 --press-at 21 --trace C:\CW\sp_test.jsonl
```

`--press-at` は模擬QSO操作イベントの時刻。再生WAVに実際の相手の呼び返しや交換ナンバーが入っていなければ、S&P交信状態は進まない。試験では適切に録音した再現データを使う。

GUIのログは Windowsでは通常 `%LOCALAPPDATA%\JARL_CW_AutoContest\diagnostics` に保存する。ログが頻繁に増える場合は、ユーザーが不要な過去ファイルを削除する。

## 検証条件

- テスト用フェイクDeepCWワーカーと疑似WAVによる、入力順序・EOF到達・CQ局選択・模擬呼出・自局指名・ナンバー・TU遷移を実行。
- アプリの送信API、CI-V `17h`、キー端子、実QSO保存 API は本試験コードから呼び出さない。
- 実際のONNXモデル、受信機IC-7300 USB Audio、Windows ASIO/WASAPI、DeepCW確定遅延、認識精度、運用時の送信は**未検証**。
- WAVは現段階で16kHz/1ch/16bitリニアPCMのみ受理。48kHz等は別途高品質リサンプリング後に取り込む。未対応フォーマットは暗黙に変換せず明確なエラーを出す。
- CPU負荷、処理ジッタ、CQ/自局コール正解率を評価する際は、元のWAVに正解ラベルと区間時刻を別途付与する。

## 既知の制約

- v0.13.0はS&P用の録音/受信診断であり、RUNパイルアップの複数局DeepCW推論はまだ統合しない。
- ワーカーの推論が再生速度に追いつけないと、入力キュー過多エラーを記録し受信候補を破棄する。保存済みのWAV自体は変更しない。
- CQの受信候補が正しい局かどうかは、実際の電波からの音響的な局同定では未確認。形態・形式上の認識を「実交信が成立した」と混同しない。

## 関連ソース

- [DeepCW公式](https://github.com/e04/deepcw-engine)（MIT、標準model.onnx、Python例）
- [v0.12.0の常駐DeepCW導入資料](DEEPCW_SP_LIVE_PILOT_v0.12.0.md)
- [S&P状態機械](SEARCH_AND_POUNCE_PILOT_v0.11.0.md)
