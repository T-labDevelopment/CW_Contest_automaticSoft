# Windows通常検証向け配布（v0.13.1）

作成日: 2026-12-01。基準ソース: v0.13.0。**アプリ本体の受信/CI-V/交信状態/送信禁止制御は変更しない。**

## 発端とセキュリティ判断

ユーザーPCの Trend Micro Apex One は、従来の `IC7300 CW AutoContest.exe` を `TROJ.Win32.TRX...` のような名称で検出・駆除した。検出名はスクリーンショット表示に依存し、**誤検知か実際の脅威かは未確認**。復元・除外設定・防御停止は行わない。検出ファイルの SHA-256 と Apex One のイベント/パターンを管理者またはメーカーへ提出し、評価結果が出るまでは隔離状態を維持する。

従来の PyInstaller `--onefile` は起動時の一時展開を伴う。今回の配布では PyInstaller **6.22.3** の `--onedir --noupx` に変更し、実行ファイルと依存ファイルを分けて通常のフォルダー配布にする。**この変更自体はセキュリティ製品による検出がなくなることを保証しない**。署名されていない新規アプリの信用評価も別問題。

## 配布A: Windowsフォルダー版（Pythonの事前導入不要）

GitHub Actionsで `scripts/build_windows.ps1` を使う。生成する `dist/ICOM_CW_AutoContest/` を**フォルダーごと**ZIPに格納し配布。ファイル単体を抜き出さず、
`ICOM_CW_AutoContest/ICOM_CW_AutoContest.exe` を起動する。設定・ログは従来のユーザーデータ保存先を維持。

- Windows x64、通常ユーザー権限。USBオーディオ/CI-Vは手動で接続する。
- DeepCW実行には別途公式ONNXモデルとPython環境が必要（v0.13.0と同じ）。
- Windows版はサンプル音声や模擬S&Pのみで先に検証し、RF送信を禁止。
- ZIPには `SHA256SUMS.txt` と `build-info.json` を付属させ、全収録ファイルのハッシュとビルド条件を確認できるようにする。
- ZIPから**信頼できる場所**に展開する。複数PCでの動作確認時は各端末でApex Oneの判定結果を記録する。

## 配布B: Pythonソース実行版（EXEを利用しない方法）

Python 3.13 x64インストール済みPCで、ソースコードのプロジェクトフォルダーを開く。

```powershell
powershell -NoProfile -File .\scripts\run_from_source_windows.ps1
```

初回は ".venv-pilot" を作成して `setuptools==81.0.0`、`pyserial==3.5`、`sounddevice==0.5.6` をインストール。以後は再利用。依存関係更新が必要な場合のみ `-Reinstall` を明示指定する。自動でOS設定や防御設定は変更しない。

## 検証手順

1. ソースとZIP、SHA256SUMSを既知のGitHub Actions成果物から入手。ダウンロード時のハッシュを照合する。
2. 展開・スキャン時のApex One結果を記録する。検出された場合は**実行・例外登録せず停止**し、管理者へ提出する。
3. 異常がなければ通常ユーザー権限でEXEを起動。RF送信は禁止のまま。
4. 同梱スクリプトではなく、検証環境上のCIが `--self-check-out` を使い、USB無接続で起動検査する。通常起動してから模擬S&P / 録音WAVリプレイを確認する。
5. GUI閉鎖、再起動、SQLiteログ、診断保存、外部ロギングTXT/ADIF、受信入力のテストを実行する。
6. **Apex One実機の検出結果**はChatGPTやGitHub Actions側では再現できないので、受入判定は実PCで行う。

## GitHub Actionsによる裏付け

Windows GitHub Actionsでは単体テスト→onedirビルド→実行時自己診断→PE/フォルダー配布物のZIP作成→全ファイルSHA-256→アーティファクトアップロードを順次実施する。アーティファクト生成成功はApex Oneでの安全判定と同義ではない。

## 公式資料

- PyInstaller 6.22.3: https://pyinstaller.org/en/stable/usage.html
- Trend Micro Apex One誤検知の問い合わせ: https://success.trendmicro.com/en-US/solution/KA-0006659
- TrendAI False Positive支援: https://success.trendmicro.com/en-US/solution/KA-0021400
