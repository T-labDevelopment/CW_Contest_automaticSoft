# CWコンテスト特化型「最も取りやすい1局」選択・交換ナンバー復号設計

- 設計日: 2026-12-01
- ベース: `work/deepcw-evaluation-2026-12-01` (v0.10.0 + DeepCW調査)
- ステータス: **設計案／動作コード変更なし／テスト未実施**
- ハードウェア: IC-7300 USB Audio + USB CI-Vを基準。外付け機器の新規設計は保留。
- 目的: すべての呼出局の完全復号を求めず、**確実に取れる未交信1局を優先し、定型ナンバーの完全交換を効率良く行う**。

## 背景・制約

- JARL ALL JA（2026）: RST + 都府県・北海道地域等の番号 + 電力記号(H/M/L/P)。2026年の対象規約を参照すること。コードの範囲や電力記号は年とバンドで異なるため固定しない。
- 全市全郡（2026）: RST + 市郡区番号 + 電力記号(H/M/L/P)。受信文字列を単に数字6桁に限定しない。都府県番号と市郡区番号を誤連結しない。
- 同一大会/同一バンド/同一コールサインの重複QSOは有効交信として数えない。別バンドは対象にできる。
- 交換ナンバーの**完全な交換**が得点条件。例として慣例の599/5NNを参照できても「599が必ず送られた」と推定してログ確定してはならない。
- JARLのCWスキマー利用許可は自律ロボットの完全無人参加を意味しない。公式許可未確認の間は監督下の実機検証とする。

## 実装対象の処理分割

```text
USB-AF -> Continuous Audio Buffer
          |-> Pitch Tracker / fast timing CW decoder -------+
          |-> DeepCW standard (single target) --------------+-> Transcript Candidates
          |-> DeepCW narrow + multi-pitch (pileup detected) -+
            -> Confidence & Phase Parser (CALL / RST / AREA / POWER / ACK)
            -> Candidate Ranker + Worked List
            -> Sticky Selected-Station Tracker (one active target)
            -> Contest-specific QSO State Machine
            -> CI-V TX Gate (no RF until separate validation)
            -> SQLite confirmed QSOs -> CTESTWIN/zLog export
```

fast timing decoderは既存実装を回帰試験の基準として再利用。DeepCWは起動時に1回だけモデルをロードしストリーム入力を解析する（未実装）。受信モデルの結果に `decoder`, `provisional/committed`, `time_start/end`, `pitch`, `track_id`, `source` を付与。DeepCWの単純stdout最終文字列に存在しない確信度を偽造しない。

## RUN（自局CQ）の専用FSM

1. `CQ_TX`: CQ TEST ... K を送信（実機TXは別途承認検証後）。送信中の自局sidetoneをCW受信候補へ混ぜない。
2. `LISTEN`: 呼出を短時間収集。音程、打鍵リズム、WPM、局候補、反復安定性、SNR、重なりを追跡。必須ではない局をすべて復号するまで待たない。
3. `SELECT_ONE`: 「完全コール」「一貫した復号」「追跡安定」「まだ同一バンドで未交信」の条件を満たす最も確かな1局を選択。コールに不明文字がある場合は未選択とし、他に確実な局がいれば後回し。採用したら `selected_track_id` を固定。
4. `REPLY`: 選択した相手に自局のRST+大会別ナンバーを送信。CI-V `17h`のACKを送信完了と混同せず、実際の送信終了/受信復帰を監視。
5. `RX_EXCHANGE`: 同一trackの受信だけで相手からのRST・ナンバー・パワー区分をパース。数値略符号N=9、T=0、必要ならA=1等は**RST/数値欄に限って**文脈限定正規化。コールのアルファベットには適用しない。
6. `QUERY`: ナンバーが不完全な場合、NR? / AGN?等で要求。失敗回数/時間上限を設定可能にし、他局のナンバーで穴埋めをしない。
7. `TU`: 必要な交換が確認できれば終了応答を送る。離脱/音声喪失/送信断なら未完了のまま。
8. `LOG_COMMIT`: 交信成立と認められたときに初めてSQLiteへ確定登録。外部ログの成否は別状態で保持。重複候補は有効得点にしない。
9. `NEXT_CQ`: 次のCQまたは未交信局の応答へ。

交信相手選択に使う「確信度」は文字列の見た目ではなく、音響追跡の連続性、復号結果の反復一致、異種デコーダーの一致、曖昧さ/衝突を別々に評価。まずルールベースで実装し実測値で閾値を決める。未知呼出符号を存在局の一覧で強制補完しない。

## 速度と確実性の両立

- DeepCW確定文字は数秒の遅れが起こり得る（AetherSDRで6～8秒の記載）。すべての確定を待つとCQ RUNが遅い。高速解析結果が複数回安定し、確実な未交信局を確認できる時は先に選択する設計候補を評価する。ただし**仮文字1回だけで自動送信しない**。
- 音が明瞭な1局ならfast decoderを先に、弱信号やコピー不足ならDeepCWの提案を照合。
- パイルアップ検出時のみ複数ピッチ追跡を起動。最初は2～5候補の処理に制限し、選択後は追跡局以外をQSO文法に混ぜない。
- 音声が数秒途切れる/ピッチ急変/CI-V周波数・モード変更/送信中/入力クリップで当該候補を無効化。残りのQSOを勝手に補完しない。
- 「対象外」を明示的に捨てる一方、CQの再開と交信候補のTTLによる破棄で状態が固着しないようにする。

## 大会別Grammar（年度別データ）

```text
ContestProfile {
  contest_id, rules_year, time_window_jst,
  permitted_bands, call_exchange,
  exchange_schema: [RST, REGION_NUMBER, POWER_CODE],
  region_code_dictionary_id, power_code_table_by_band,
  cut_number_policy, allowed_response_templates,
  duplicate_key: [contest_id, band, normalized_callsign]
}
```

- ALL JA: 地域 = 都府県/北海道地域（例: 11, 101）。得点/マルチ規定は公式規約テーブルから読み込む。
- 全市全郡: 地域 = 市/郡/区番号（例: 100116など）。各地区の妥当性を公式一覧で検証する。
- RSTは標準599に限定せず、実際に受信したものを保存。通話文脈上の5NNは599と展開できるが、解読できない文字は欠損情報として保存する。
- 「対象外の数字文字列」には辞書による自動修正ではなく再送要求を優先。

## 測定・合否案（未測定）

模擬音声を使い、単独/2局/3局、音程差0/12.5/25/50/100Hz、20/30/40 WPM、QSB・QRN・near/far・タイミング重複を評価。
指標: (1)初回呼び返しまでの時間、(2)正しい1局を選べた割合、(3)誤呼出の件数、(4)交換ナンバーの誤確定、(5)QSO成立率、(6)再送回数、(7)CPUとドロップ数。
**文字誤り率が低いことだけでは採用しない**。同じRF条件で高速デコーダー単独、DeepCW標準単独、ハイブリッド、狭帯域MULTIを比較する。
実機送信はIC-7300 CI-V安全確認、手動ARM、即時STOP、低出力ダミーロードで検証した後に限定。

## ソース

- JARL ALL JA 2026: https://www.jarl.org/Japanese/1_Tanoshimo/1-1_Contest/allja_rules.html
- JARL 全市全郡 2026: https://jarl.org/Japanese/1_Tanoshimo/1-1_Contest/acag_rules.html
- JARL 市郡区等一覧: https://www.jarl.org/Japanese/1_Tanoshimo/1-1_Contest/jccjcg.php
- DeepCW公式: https://github.com/e04/deepcw-engine
- DeepCW WEB実装: https://github.com/e04/web-deep-cw-decoder
- 作者解説: https://zenn.dev/e04/articles/1408d7b03d78cb
- AetherSDR 深層CWの確定表示遅延: https://docs.aethersdr.com/cw-decoder
- CW数値略符号の参考（ARRL）: https://www.arrl.org/news/view/february-and-march-arrl-dx-contest-weekends-loom

設計案であり、上記によるQSO成立率向上は**仮説**。実機や音声データで未検証。既存のコード・Windows EXEは変更していない。
