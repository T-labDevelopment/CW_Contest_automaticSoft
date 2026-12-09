# 外部コンテストロギングソフト連動仕様 — 2026-12-09

## 確定事項
ユーザー指定の外部ロギング対象は CTESTWIN または zLog令和版。選択式で一方を使用する。既存設定 NONE は未接続/試験用として維持する。その他のロガーは今回の対象外。既存の internal SQLite、CTESTWIN TXT、zLog ADIF 出力を維持する。自動CW交信機は受信・選局・交信状態・応答制御を担当し、外部ロガーは得点/マルチ・提出用ログの管理を担当する。ロガーから無線機にCAT/CW/PTTを送らない運用を前提に、CI-V/キーイングの単一所有を維持する。RUNの固定周波数・強信号優先方針は変更しない。

## 既存実装
src/cwcontest/external_logging.py と tests/test_external_logging.py。内部保存後に選択ロガー用の全件スナップショットを原子的に更新する。CTESTWIN TXTはJST、年月日 時分 CALL MHz CW 送信RST+NR 受信RST+NR。zLog ADIFはUTC、CALL、BAND、FREQ(既知の場合)、MODE、RST_SENT/RCVD、STX_STRING/SRX_STRING、STATION_CALLSIGN等を出力する。未成立QSOは出力しない。実際に成立し内部記録された重複QSOは監査上保持する。外部ファイル更新成功は外部ロガー登録成功ではない。実アプリ取り込み/採点一致は未検証。スナップショットを既存外部ログへ何度も追加インポートする運用は避ける。

## リアルタイム連動の検討（未確定・未実装）
- CTESTWIN: 公式 FileImport の WSJT-X ログ取り込みに N1MM Logger+ ADIF UDP broadcast 受信がある。CWおよび送信/受信RST、英字電力記号を含むNR、日付またぎ、周波数、dupe、得点/マルチの実アプリ試験を行う。ADIF STRING欄を取り込むと断定しない。公式マニュアルで通常ADIFインポートの受信NRに APP_N1MM_EXCHANGE1 等、送信NRに STX/COMMENT/固定文字等の選択肢が示される。UDP受信確認と通常インポートの挙動を混同しない。UDPの送信成功は登録確認ではない。直接連携が不成立なら既存TXTを維持。
- zLog令和版: ADIF/CSV等のインポート、ZyLO拡張、Z-Server共有の公開機能を調査。外部から安全にQSOを登録できるAPIが確認できるまで直接書込を実装しない。Z-Serverはマルチオペ用の共有機能であり、単独局の連動に必須とはしない。既存ADIF取り込みを優先実証。
- 実連携では内部記録を先に耐久保存し、QSO固有IDで送信/未確認/登録確認/要手動照合の状態を管理する設計候補。確認のないUDPを無条件に再送しない。既存実交信ログの訂正、再開、外部ロガー停止時の復旧、手入力分を含む重複照合を検証する。LG8/ZLO/ZLOXの直接書換え禁止。自動提出禁止。既存ログの削除・置換は行わない。

## 仮想試験の分離
仮想GUIの既定経路は従来どおりJSON/WAVのみで、実ログ、外部ログ、UDP送信は行わない。外部ソフトとの連動を検証する場合は、明示的に分離した試験用ログ/設定/出力先を利用する。実運用プロファイルへの送信禁止。試験の成立QSOと保留/中止/誤認識を区別し、仮想データは提出不可。今後の試験対象: 正常RUN/SP、未成立除外、重複再送、JST/UTC日付境界、ALL JA/ACAG電力記号保持、実周波数維持、外部ロガー停止/復帰、実ロガーの画面・得点照合。仮想テストのみで実ソフト互換と判定しない。

## 参照（2026-12-09確認）
- CTESTWIN ファイルのインポート https://ctestwin.echo.jp/CTWHELP/FileImport.html
- CTESTWIN 公式 https://ctestwin.echo.jp/
- zLog令和版 https://use.zlog.org/
- zLog リリース履歴（ADIFインポート等） https://use.zlog.org/downloads.html
- zLog Z-Server https://use.zlog.org/manual/server_setup.html
- zLog ZyLO https://use.zlog.org/manual/ZyLO%E6%8B%A1%E5%BC%B5%E6%A9%9F%E8%83%BD.html

今回の変更は仕様追加のみ。既存のコード/テスト、実機ブランチ、mainは変更しない。
