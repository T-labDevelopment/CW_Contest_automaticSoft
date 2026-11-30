# v0.12.0 DeepCWライブ受信・S&P状態管理パイロット

**実装範囲：USB受信データ→外部DeepCW常駐推論→S&P候補検出／自局呼び返し認識→模擬送信文の表示。実際のRF送信・自動ログ記録は行わない。**

## 基準環境と依存関係

| 部分 | バージョン／位置付け |
|---|---|
| Windows GUI・プロジェクト | CW AutoContest v0.12.0 / Windows x64 / Python 3.13で構築 |
| Pythonライブラリ（GUI） | 既存 pyserial 3.5, sounddevice 0.5.6 を変更しない |
| DeepCW推論用Python | 別途ユーザーが指定する Python 3.13 x64（公式の `decode_morse.py` を読み込む） |
| NumPy | 2.5.5（DeepCW用外部Python側のみ） |
| ONNX Runtime | 1.32.0 / CPUExecutionProvider（DeepCW用外部Python側のみ） |
| DeepCW | e04/deepcw-engine の標準 `model.onnx` + 同じリビジョンの `model.onnx.json` + `examples/python/decode_morse.py`（ローカル配置） |

パイロット段階では DeepCW モデル、ONNX Runtime、上流ソースをCW AutoContestのEXEには同梱しない。OpenAI等の外部API不要。起動後の推論はローカル処理。アップストリームモデルの実際の正確性／Windows CPU負荷は未検証。

## Windowsへのセットアップ例

```powershell
# Python 3.13 x64、Gitを導入済みの環境。プロジェクトのgitリポジトリで実行。
py -3.13 -m venv .venv-deepcw
.\.venv-deepcw\Scripts\python.exe -m pip install numpy==2.5.5 onnxruntime==1.32.0
# DeepCWは上流の独立したGitリポジトリとして取得し、更新時はコミットSHAを確認
# git clone https://github.com/e04/deepcw-engine.git <任意のローカルディレクトリ>
```

Windows GUIの「DeepCWライブ」領域で以下を選択する。

1. **Python実行ファイル**：上記の `.venv-deepcw\Scripts\python.exe`。
2. **DeepCW公式Python例**：`deepcw-engine\examples\python\decode_morse.py`。
3. **ONNXモデル**：`deepcw-engine\model.onnx`（**標準モデル**のみ。狭帯域モデルは今版のライブ経路で未対応）。
4. **モデルメタデータ**：`deepcw-engine\model.onnx.json`。

「USB直結設定を適用」→無線機・USB Audio選択→設定保存→「無線機確認」でCI-V `19 00`と周波数・CWモード取得→「DeepCWライブ受信開始」の順。外部モデルのパスは別ファイル `deepcw_paths.json` に保存する。実際の送信制御は一切行われない。

## 処理構成

```text
IC-7300 USB Audio / 16kHz・1ch・PCM16
    │
    ├── 既存8秒窓/4秒周期の受信テスト (Goertzel) → 既存候補表示
    │
    └── 非ブロッキングPCMキュー (最大128×2048サンプル)
           │
           └── 外部Python常駐ワーカー
                  ├ 63-tap FIR→16,000→3,200 Hz 間引き (5:1)
                  ├ 標準モデル/メタデータを一度ロード
                  ├ 最初2秒、以降1秒ごとにDeepCW公式 Decoder.step()
                  ├ 確定した追加文字列のみJSON行で送信
                  └ 最長120秒で文脈を再初期化・ONNX Sessionは維持
                         │
                         └── S&Pライブ専用状態管理
                              CQを受信 → 対象局を選択 → 模擬呼出ボタン
                              → 自局コール指名を待つ → 定型NRを受信
                              → 模擬NR返信ボタン → TU/QSL待ち → 未保存の候補表示
```

**音声取り込みは一つのデバイスから一度だけ**。DeepCWの入力キューに遅延が生じてもAudio入力をブロックせず、復号文脈と交信候補を破棄する設計。周波数・モード変更、CI-V切断、入力途切れ、クリッピング、ユーザー停止時も候補を無効化する。

## S&Pの安全ゲート

- `CQ`局の呼出が末尾 `K` / `KN` とともに1局へ特定できるまで選択しない。
- 既交信局は呼出候補から除外（大会・バンド別SQLite照合）。
- 模擬呼出文の表示後、**正確な自局コールサイン**が復号されるまではナンバー交換に進めない。
- 他局宛ての呼び返し、複数コールが混在した復号では対象局への指名と判断しない。
- `5NN` / `599` + 2～6桁+H/M/L/Pの定型NRを要求。不明な文字は補完しない。大会・年度別の番号妥当性評価は今後の段階で強化する。
- 実際のCQ局が呼び返したことは文字列だけでは確証できない。音響上の局同定（ピッチ・タイミング）と相手局の反復確認は今後の評価項目。
- `TU` 等を受信しても実QSOとしてSQLiteやCTESTWIN/zLogに保存しない。相手局が実際に当局の送信を受信した事実もなく、今版は画面上の模擬進行のみ。
- CI-V `17h`、USB KEY、送信ボタンは使わず、**RF送信禁止**を維持。コンテストの完全自律運用可否も未確認。

## 実装内容と未検証

**実装・静的/モック検証:** ライブプロトコル（実PCM→常駐ワーカー）、2秒以降の逐次推論呼び出し、単一局S&P状態遷移、GUI状態表示・模擬送信文表示、ファイル別保存、外部ワーカー異常時停止、テストの模擬音声入力。実際のDeepCW推論を用いずに実行できるフェイク上流モジュールのプロトコル統合テストがある。

**未検証:** 本物のDeepCW ONNXでのリアルタイム復号、CPU負荷・メモリー負荷、IC-7300/IC-705のUSB音声取得、実際の他局への応答とナンバー交換、Windows EXEの今回のビルド（GitHub Actions結果確認まで）、自動ログ登録・自動送信。モデル再初期化時の受信データ境界は実測で検証する。

## 今後の追加フェーズ

- 第1段階: IC-7300からUSB音声だけを取得し、本物のDeepCW ONNXモデルでCQ認識・誤認率・確定遅延を測る。
- 第2段階: 実際のCW局の録音リプレイで複数CQ/重複局/他局宛て応答/弱信号を測り、必要な時だけ狭帯域複数局復号を追加する。
- 第3段階: 相手局確定後の単一局追跡・ナンバー解析に標準モデルを使い、交信状態を正しく終了できるか試験。
- 第4段階: CI-V送信抑止・タイムアウト・安全停止、実機ダミーロード試験および規約確認が終わるまでRF送信を実装有効化しない。

## 出典

- e04/deepcw-engine: https://github.com/e04/deepcw-engine
- 標準モデルのmetadata、README、Python例の参照実装: https://github.com/e04/deepcw-engine/blob/main/examples/python/decode_morse.py
- ONNX Runtime 1.32.0 Windows x64 CPython 3.13: https://pypi.org/project/onnxruntime/1.32.0/
- NumPy 2.5.5 Windows x64 CPython 3.13: https://pypi.org/project/numpy/2.5.5/
- モデルライセンス: https://github.com/e04/deepcw-engine/blob/main/LICENSE （2026-12-01時点 MIT）

※本資料は実装済み部分と実機未検証部分を明示している。実機との正確な接続や送信実績を主張しない。
