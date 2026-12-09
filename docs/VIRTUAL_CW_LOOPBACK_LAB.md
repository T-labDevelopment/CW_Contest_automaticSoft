# Virtual CW loopback lab v0.1 / host v0.15.0
独立の仮想相手局を別Pythonプロセスとして起動し、16kHz mono PCM WAVを双方向に渡す。既存のGoertzel復号・RUN/S&P状態機械・CI-V 17hフレーム生成を再利用し、実機・COM・サウンドデバイス・ネットワーク・実交信ログは一切使用しない。送信計画をCI-Vフレーム化した後、仮想CW音声に変換する。仮想相手は独立した固定速度振幅デコーダーで送信音声を解読し、正しくなければ応答を拒否する。受信文字列の直接注入ではない。テスト用識別子はT0TEST/T1TEST（実運用不可）。

## 実行
Windows PowerShell、Python 3.13。リポジトリのルートから:
```powershell
$env:PYTHONPATH = "$PWD/src"
python -m cwcontest.virtual_loop --mode SP --scenario normal --out lab-results/sp-normal
python -m cwcontest.virtual_loop --mode RUN --scenario normal --out lab-results/run-normal
python -m unittest discover -s tests -p test_virtual_loop.py -v
```
出力先は新規ディレクトリのみ。result.json、各ターンのTX/RX WAV、CI-Vフレームhex、復号結果・処理時間、仮想QSOプレビューを保存。例外はERRORとしCLIは非0。異常シナリオでは指定の待機状態が合格であり、交信成立ではない。実ログ保存は禁止。

| モード | シナリオ | 期待状態 |
|---|---|---|
| RUN | normal | COMPLETE |
| RUN | silence | WAIT_CALL |
| RUN | bad_nr | WAIT_EXCHANGE |
| SP | normal | COMPLETE |
| SP | silence / wrong_pickup | WAIT_PICKUP |
| SP | bad_nr | WAIT_EXCHANGE |
| SP | missing_tu | WAIT_TU |

別テストで相手が誤った送信音声を拒否することを確認する。自己署名・既存実機版を変更しない。現版はターン単位のファイルベース仮想通信。連続ストリーミング・仮想COM/USB・GUI本体との連結・QRM/速度変動・DeepCW実モデル・リアルタイム遅延は未検証。仮想局の生成と送信用PCM化は同一符号生成器を使うが、受信側Goertzelと仮想局側固定速度復号は別実装。自局指定・NR・TUを個別区間として送る。実機送信の許可を意味しない。
