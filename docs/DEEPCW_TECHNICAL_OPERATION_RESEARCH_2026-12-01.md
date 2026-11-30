# DeepCW詳細技術調査とUSB直結CW AutoContest運用計画

調査日: 2026-12-01
対象実装: CW AutoContest v0.10.0 / 初代IC-7300 USB Audio + CI-V / Windows x64
状態: **設計調査・評価計画のみ。DeepCWライブ統合・実機交信は未実装・未検証**。
上流参照: e04/deepcw-engine（README/Licence/ONNX metadata/Python decoder）、e04/web-deep-cw-decoder（公開Webアプリ実装）。

## 決定事項と守る境界

- 初期パイロットはUSB直結でPC完結。外部ハードウェア設計は保留し、既存v0.10.0機能を改変しない。
- DeepCWは **CW受信音声→復号候補** に専用利用。局選択・コンテスト文法・再送要求・交信FSM・CW送信はAutoContestが担当。
- 国内JARLコンテストRUN局の優先目標は「全局復号」ではなく「曖昧さの少ない未交信1局を選んでQSO成立」。S&Pでは1局追跡を基本とする。
- 実機送信は初期禁止。CI-V 17hを送信する前に機種識別、CW/CW-R、周波数、BK-IN、送信状態、オペレーター許可と停止処理を検証する。

## DeepCW公開実装で確認できたこと

| 項目 | 事実 |
|---|---|
| モデル形式 | ONNX。Python例ではonnxruntime CPUExecutionProvider利用 |
| 標準モデル | model.onnx + model.onnx.json。3,200Hz, FFT=256, hop=48、400–1200Hzの65周波数ビン |
| 狭帯域モデル | model_narrow.onnx + model_narrow.onnx.json。中心800Hz±12.5Hz、3周波数ビン |
| 出力 | 42クラス（欧文 A–Z、数字、いくつかの記号と空白、blank） |
| 復号手順 | 音声→STFT→スペクトログラム正規化→ONNX推論→CTC greedy→重複ウィンドウのposterior stitch |
| Python参照処理 | 最長12秒窓、最初2秒の保留後に1秒ずつ推論、左4秒の再解析文脈、確定保護に2秒 |
| 公式WebアプリのMULTI | 複数候補の周波数を検出・追跡し狭帯域モデルで復号。現行公開コードにはPILEUP_MAX_PEAKS=5、検出閾値12/9dB、判定8秒窓がある |
| 公式Webアプリでの高精度表示 | 暫定・確定文字や時間位置・文字ごとの品質に近い情報を表示。Python WAV例のstdout文字列はそのままでは同等の詳細情報を提供しない |
| ライセンス | 2026-12-01に上流 main の LICENSE を直接確認し MIT。同名リポジトリの古い検索索引に異なる表示があるので採用コミットで再確認すること |
| 動作環境 | ネットワーク送信せずローカル推論可能。Web版は初回モデル取得あり。AutoContestのEXEにはモデル・ONNX Runtimeをまだ同梱していない |

2026年11月27日更新の作者解説は、数kHz帯域で数百局同時復号可能と説明しているが、上流Web実装で確認できる同時候補制限は5。双方を同一の性能実証として扱わない。また作者のCERベンチマークはAWGN下であり、同一ピッチ・同時符号のパイルアップ精度を保証しない。

DeepCWはモデルが前後文脈で復号を変更する場合がある。表示直後の仮文字でCW送信や確定ログ登録を行ってはならない。外部AetherSDR統合資料は、確定まで約5–7秒保留される場合を述べる。実効遅延は自前のIC-7300 USB/Windows環境で測定する。

## v0.10.0との差

現在の src/cwcontest/deepcw_bridge.py は **外部Pythonのdecode_morse.pyを一時プロセスで起動するWAV一括復号のみ**。モデル同梱なし、ライブ復号なし、MULTIなし、文字ごと信頼度なし。stdout最終文字列は未確認候補としてしか扱わない。既存のGoertzel復号は回帰試験用に残す。

## パイロット向けの推奨ランタイム構成（未実装案）

IC-7300 USB Audio
→ AudioCapture（連続収録、timestamp、別スレッド、オーバーフロー検出）
→ SignalTracker（任意で複数CWピッチを検出、候補ID・周波数・変動・SNR）
→ DeepCWDecoder（ONNX Runtimeを起動時1回ロード。標準版単一局 / 狭帯域版候補追跡）
→ TranscriptEvents（provisional / committed を別に扱い、char timestamp と lane識別を持つ）
→ ContestCandidateSelector（完全なコールサイン、同一局継続、コンテスト文脈、worked list）
→ QSO State Machine（選択局固定、呼出の再確認、NR?、交信キャンセル）
→ CI-V Tx Gate（別途実機検証が終わるまで送信無効）
→ SQLite（完了QSOだけ確定）→ CTESTWIN / zLog向け出力

- USB AudioをWASAPI等から取得し、元レートのデータとタイムスタンプを維持。上流モデル入力はメタデータに従い3.2kHzに高品質リサンプリングする。
- モデルとメタデータは同一上流コミットから取得し、SHA-256を記録。外部からの自動取得・更新をパイロットの必須条件にしない。
- 実装時は stable な Python/NumPy/ONNX Runtime のバージョンを統一し、CPUExecutionProviderでのWindows x64実測から始める。
- MAIN受信は標準モデル（既知相手・S&P・交換ナンバー）を基本とし、RUN CQ応答で混信が観測された場合にのみ狭帯域候補検出を有効化。候補数は当初2–5局上限を持たせる。数百局復号を目標にしない。
- 選択した局を追跡する間、別laneから受信した交換ナンバーを絶対に混入させない。無音・信号消失・QRM・機種/周波数変更・自局送信中は候補を破棄/再確認。
- コールサインDBや書式による補正は「候補」止まり。存在するコールに強制補完して確定しない。
- CI-V FBの肯定応答は実RFの送信完了を示さない。送信後の経過時間とTX/RX復帰・停止状態を別に扱う。
- Windows GUIでは「暫定受信」「確定受信」「選択局」「保留/再送」「送信禁止」を独立表示し、ログビューとは区別する。

## 運用シナリオ

### RUN：自局がCQ
1. CQ送信終了後、USB Audioの自局sidetoneを除外し、受信を開始。
2. 単一局で明瞭なら標準モデルの候補を評価。2局以上の呼出らしき音響トラックがあればMULTI候補処理へ。
3. 不完全なコールより、認識確度の高い未交信局を優先して選択。他局全数復号不要。
4. 必要なら部分指定で呼び直し、選択局の同一性と交換ナンバーを確認する。未確定の場合はAGN?/NR?。
5. 完了したQSOだけ内部ログへ保存し、外部ログへ出力する。自動送信許可は実機/規約検証後に限定。

### S&P：他局に応答
- 狙ったRUN局を標準モデルで追跡。周波数変更直後の古い文字列を使わない。
- バンドやモード、相手コールを確認し、worked-listと照合してから発呼。パイルアップ中は相手局の送信終了を検出。

## 実証計画

Phase A（モデル単独）: 同一のWAVデータを標準/狭帯域/既存Goertzelで比較。20/30/40WPM、強弱、QSB、近接2局（音程差0, 12.5, 25, 50, 100Hz）と異タイミング/同期を混ぜる。結果は「コール候補正解率・誤確定率・初回確定遅延・CPU負荷」で評価。
Phase B（ライブ受信）: IC-7300 USB AFを送信禁止で取り込み。音声途切れ、CWピッチ変更、AGC/IF帯域変更、再起動を検証。
Phase C（交信判定）: 実録音リプレイで候補選択・再送・放棄・ログ確定前プレビューまで。自局送信はダミーシミュレータへ。
Phase D（実機送信）: 明示ARMと緊急中止、Dummy load / 低出力 / 送信条件検証を先に通し、人間監督付きで単発QSO、次に複数QSOへ。JARL完全自律参加の可否は別途主催者確認。
合格基準: 誤コール確定・重複局の有効QSO誤登録・他局のナンバー混入・送信ゲート逸脱をまず0件にする。一般的CERだけで採否決定しない。

## 確認済み出典

- https://github.com/e04/deepcw-engine (README / LICENSE / metadata / examples/python/decode_morse.py)
- https://github.com/e04/web-deep-cw-decoder (src/const.ts, src/hooks/usePileupDetection.ts, src/hooks/usePileupDecode.ts, src/utils/spectrogramUtils.ts)
- https://zenn.dev/e04/articles/1408d7b03d78cb (2026-11-27更新の作者解説)
- https://docs.aethersdr.com/cw-decoder (AetherSDR統合の暫定文字確定遅延の説明)
- https://github.com/T-labDevelopment/CW_Contest_automaticSoft/tree/work/usb-pilot-qso-simulator-v0.10.0 (比較対象ソース)

ソフトウェア変更なし。現行実行EXEも変更なし。実機動作を「確認済み」と記載してはならない。
