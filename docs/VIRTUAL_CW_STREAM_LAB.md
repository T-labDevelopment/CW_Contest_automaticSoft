# Virtual CW Lab v0.2 — PCM連続通信
v0.1のWAV交換試験を残し、別プロセス間の永続stdin/stdoutパイプを追加。通信データは16kHz/16bit monoの20ms PCMブロックのみ。WAVは診断保存専用。送受信のターン境界は無音から検出する。20WPMでは単語間隔420msのため、信号後600ms連続無音で区切る。最初から無信号なら1秒で保留。受信タイムアウト・短いブロック・上限超過はエラー。相手局は受信PCMから独立復号し、期待と違えば拒否。
 
実行（Windows PowerShell、Python 3.13.5、ルートから）:
```powershell
$env:PYTHONPATH = "$PWD/src"
python -m cwcontest.virtual_stream --mode SP --scenario normal --speed 1 --out lab-results/sp-stream
python -m cwcontest.virtual_stream --mode RUN --scenario normal --speed 1 --out lab-results/run-stream
python -m unittest discover -s tests -p "test_virtual*.py" -v
```
--speed 0 は高速回帰試験、1 は20msごとの実時間送出。各ターンの音声長、受信先頭信号、受信終了待ち、復号後処理、壁時計時間をresult.jsonへ記録。値はPCのスケジューリング込みであり、実RF遅延ではない。相手局は同一PIDで全ターン処理。早期保留時は相手局の残りターンがEOFで終了する場合があり、正常完了時の非0終了は失敗扱い。
 
制約: 固定700Hz/20WPM、クリーン音、半二重、ターン制御は既存FSM、受信は発話末尾でまとめてGoertzel復号する。文字単位ストリーミング復号、実GUI/仮想COM/仮想USB Audio、CI-V読取応答、DeepCW、QRM・可変WPM、実機は未対応。実RF・実ログ保存なし。既存の実機ソースは変更しない。
