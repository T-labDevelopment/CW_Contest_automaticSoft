# Z-Server直接接続クライアント試作 (2026-12-23)

対象ホスト: 既存の自動CW Windows Portable 0.15.0 の開発ブランチ。製品版への統合前のソース実行専用パイロット。単独ロギングの既存動作には変更を加えない。

## 互換性基準・調査

- zLog令和版 正式リリース3.0.5.1 (ZLOG3051, 2026-12-09)、コミット 0660afe8e8ecaaa722afe4a48225cc7d4e284cf3。公開クライアントの UZLinkForm.pas、UzLogQSO.pas、UzLogGlobal.pas、UzlogConst.pas、UzLogAdif.pas を照合。
- Z-Server 3.0.0.0 (ZSVR3000) を対向検証候補とする。公開リリース告知は確認したが、GitHub APIの旧リポジトリからの移転応答およびリリース取得404のため正式版サーバーコミットは今回固定できなかった。旧 JR1LQK/zServer の UServerForm.pas は GETQSOIDS/GETLOGQSOID/SENDRENEW 等の補助資料として参照したに留める。現行サーバーの動作を旧実装から断定しない。
- TCP、CRLF、#ZLOG#、BAND/OPERATOR/PCNAME、BEGINMERGE/GETQSOIDS/GETLOGQSOID/SENDRENEW/ENDMERGE、PUTQSO。GETLOGQSOIDのID列は末尾空白を付け20件ずつ要求。送信成功を登録ACKとして扱わず、ID一覧と全QSOを読み戻し、同一ID・内容・由来を照合する。
- 31項目のZLOGQSODATA形式、Delphi TDateTime (1899-12-30基準、国内JST)、~区切り、引用符、真偽値0/1、モード・バンド列挙、kHzの周波数、電力区分P/L/M/H、TX0–15、QSOID TTSSSSRRCC。QSO IDはzLogの版番号2桁を含む。送受信の文字コードは日本語Windows ANSIに合わせ暫定CP932、送信行は255バイト以下。実サーバーでの文字コード、文字数限界、日時/時刻丸め、周波数の精度及びマルチ得点算出は要実測。
- QSO内容照合ではサーバー側で再算出しうる得点・マルチフラグを除外する。未知のコマンドを無線機制御に転用しない。競合・不完全スナップショット時は自動上書きしない。

## 構成

| ファイル | 責務 |
| --- | --- |
| src/cwcontest/zlink_protocol.py | コマンド生成・CP932/CRLFフレームと31項目コーデック |
| src/cwcontest/zlink_store.py | スコープ・永続outbox・サーバーキャッシュ・取得履歴・集合表示 |
| src/cwcontest/zlink_client.py | 明示的な1回同期（接続→ID取得→全件照合→任意送信→再読み戻し） |
| src/cwcontest/zlink_pilot.py | 試験用ソースCLI、既存DesktopStorage/SQLiteから選択した成立QSOだけを登録候補とする |
| tests/test_zlink_pilot.py | 独自仮想TCP対向・テスト |
 
SQLは既存 contest_log.sqlite3 に追加テーブルだけを作る。既存qsos/CSVを編集・削除しない。送信候補にはローカル行IDを紐付ける。接続先・ポート、自局、開催期間、大会、PC名とTX番号別に分離。PC名/TX番号は端末間で一意にすること（サーバー側で強制できることは未確認）。大会や自局コールはQSOフレームからは確認できないため、接続前に利用者の明示的確認を要求する。

| 状態 | 意味 |
| --- | --- |
| PENDING | SQLiteに永続保存、まだ送信を試みていない |
| UNCONFIRMED | 送信試行を先に永続保存したが、サーバーでの同一内容は未確認 |
| CONFIRMED | サーバーから同一ID・同一内容を読み戻した |
| CONFLICT | 既存IDとの差異、または確認済みデータの消失。手動解決が必要 |
| SNAPSHOT | 他端末由来の最後の完全取得データ |

同期中の不完全応答・IDの版不一致・他大会の日付では集合キャッシュを更新しない。送信試行後の失敗・中断ではUNCONFIRMEDを維持し、次回接続でも盲目的な再送をしない。確認済みローカル＋同じリモートQSOを集合表示で一つに折り畳む。別IDの実重複・ID衝突は残す。受信リモート行はローカルCSVに挿入しない。通信後の集合結果はあくまでスナップショットで、常時接続によるリアルタイムの既交信判定ではない。

## 隔離環境での使用例（実サーバー試験時）

専用試験ディレクトリに既存GUIの設定と架空QSOがあること。設定には自局と開始・終了JSTが必要。実際のコンテストや既存の本番ログは使わない。例のアドレス/ポートは仮設定で、サーバーで指定した実値に合わせる。初期実装の平文TCPはIPv4ループバックまたは明示許可したRFC1918隔離LANに限定。

```powershell
$env:PYTHONPATH="src"
$common=@("--data-dir","C:\\zlink-test-A","--host","127.0.0.1","--port","9000","--pcname","TEST-A","--operator","JA1AAA","--tx","1")
python -m cwcontest.zlink_pilot list-local @common
python -m cwcontest.zlink_pilot stage @common --local-id 1 --cq --confirm-test-scope
python -m cwcontest.zlink_pilot sync @common --confirm-test-scope
python -m cwcontest.zlink_pilot sync @common --confirm-test-scope --upload
python -m cwcontest.zlink_pilot collection @common
```

別端末ではPC名、TX番号およびデータディレクトリを変える。ローカル以外への実験接続には `--allow-unverified-lan` を追加する。--upload なしは読むだけ。オフラインでのローカル記録は従来通りであり、同期対象は現段階では明示選択された成立QSOのみ。CLIまたはPython APIからのステージは自動ロガーからの自動outbox登録を意味しない。

## 検証と残課題

2026-12-23 / Linux / Python 3.12.16: 仮想TCP対向12テスト合格。全体unittest 236件、成功202、スキップ34、失敗0。実サーバー/zLog、Windows実行ファイル、RFの実機試験は未実施。
- 2クライアント、ローカルログ保全、既交信の集合スナップショット照合、実重複の保持
- 送信直後切断（サーバー保存済み／未保存）、再接続で読み戻し、再送抑止
- ID衝突、サーバー削除、取得欠落、範囲外開催期間、BEGINMERGE拒否、異なる版番号
- 分割CRLF、CP932/引用符、異常フレーム、20件を越える取得

今後: Z-Server正式版のソースおよび実行環境を確保して実際の通常zLog端末と複数接続検証。平文/TLS/認証、受信中の編集/削除、同期ロック、サーバー得点・マルチ計算の一致を確認する。点数は送信データに暫定値を置いており公式集合成績とはみなさない。次に実運用用の永続常時接続/差分同期、ローカル成立時の同一トランザクションoutboxステージ、自動交信のフェイルクローズ、選択UI・集合ログ表示・集計を実装する。初期試作は実送信・RUN周波数変更・外部ロガー出力・標準GUIに変更を加えない。

## 参照（ソース／公開資料）

- https://github.com/jr8ppg/zLog/releases/tag/ZLOG3051
- https://github.com/jr8ppg/zLog/blob/0660afe8e8ecaaa722afe4a48225cc7d4e284cf3/zlog/UZLinkForm.pas
- https://github.com/jr8ppg/zLog/blob/0660afe8e8ecaaa722afe4a48225cc7d4e284cf3/zlog/UzLogQSO.pas
- https://github.com/jr8ppg/zLog/blob/0660afe8e8ecaaa722afe4a48225cc7d4e284cf3/zlog/UzLogGlobal.pas
- https://github.com/jr8ppg/zLog/blob/0660afe8e8ecaaa722afe4a48225cc7d4e284cf3/zlog/UzlogConst.pas
- https://github.com/JR1LQK/zServer/blob/master/UServerForm.pas (旧実装・補助資料)
- https://use.zlog.org/manual/server_setup
- https://use.zlog.org/manual/zlink_howto
- https://groups.io/g/zlog-users/topics?after=1774223442168874221&page=5 (Z-Server 3.0.0.0告知)
