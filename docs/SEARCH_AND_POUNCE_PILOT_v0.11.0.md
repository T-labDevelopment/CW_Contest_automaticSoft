# S&P（呼び回り）モード／USB直結パイロット v0.11.0

設計・実装日: 2026-12-01

## 仕様

- RUN（自局からCQ）に加えて、S&P（相手のCQに応答）を選択可能。GUI上の設定は `operation_mode=RUN|S_AND_P`。設定ファイルは旧データと互換、未指定ならRUN。
- CQ局を受信 → 交信済み局を除外 → 自局コールサインで呼ぶ予定文 → **相手から自局コールを明示的に指定された場合のみ**交信を進める → 相手のRST+NR受信 → 自局RST+NRを送信する予定文 → 相手のTU/QSL確認 → 模擬交信成立。
- 選択局のCQは一意に認識できること。複数局のCQが混ざり選局が不確かなときは待機。CQを受信していない音声から呼び回りを開始しない。
- 応答なし、他局指定、部分的な自局コール、交換ナンバー未確定、終了承認なしは**未成立**で、次の段階へ進まない。受信対象は他局のCQから選択した局に固定し、取り違えを防ぐ。
- 再呼出しの時間/回数や他局のTU表現は実装時の個別検証対象。v0.11.0模擬試験では終了承認は `TU` または `QSL` を明示的に要求。
- RUNとS&Pは同じ帯域・モード・SQLite既交信判定・大会別NR形式を共用。
- 模擬交信の出力は `TX_PLAN` / `RX_SIM` / `CHECK` / `STOP` のトレースのみ。**実際の無線機へは一切送信せず、SQLite/CSV/CTESTWIN/zLogにもQSOを記録しない。**

## 実際の自動交信に向けた未実装事項

- USB AudioのDeepCWライブ復号と、複数局からのCQ局選択・相手局応答の追跡
- 送信完了と受信再開の物理状態検出／CI-V 17h送信ゲート／STOPとタイムアウト
- 音声の誤認識時の再送、正しいNR確認、相手の終了承認の多様な表現への対応
- 実機試験、主催者の自律無人参加可否、交信成立後の外部ロガー自動登録

## 出典

- ARRL Contest Basics: https://www.arrl.org/contest-basics
- ARRL HF Contesting Guidelines（S&Pでの自局コール送信）: https://www.arrl.org/hf-contesting-guidelines
- JARL Contest FAQ（ナンバー未交換の扱い）: https://www.jarl.org/Japanese/1_Tanoshimo/1-1_Contest/q_and_a.html

この機能のソフトウェアテストは無線機・実電波を用いた検証に代わらない。
