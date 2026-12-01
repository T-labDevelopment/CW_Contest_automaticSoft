# Windows Authenticode署名・配布手順（v0.14.0）

**2026-12-01時点: 署名スクリプトを整備。署名用の信頼済み証明書は未提供のため、署名済みEXEは未作成。**

## 適用範囲

- `IC-7300 USB` パイロットのコード動作を変えず、`PyInstaller --onedir --noupx` のまま配布。
- 署名対象は製品実行ファイル `ICOM_CW_AutoContest.exe`。GitHub Actions製のZIPは**署名なしの検証成果物**であり、署名済み製品とは扱わない。
- 自己署名証明書は、一般PCのセキュリティ警告対策として使わない。署名が付いていてもWindows SmartScreenやTrend Micro Apex Oneの検出を回避できる保証はない。

## 署名前に必要なもの

1. Windows 11 x64のビルド/署名用PC、最新のWindows SDK SignTool、検証済みの`dist/ICOM_CW_AutoContest`フォルダー。
2. 信頼されたCA発行の **コード署名用証明書**。署名者のWindows証明書ストア `CurrentUser\\My` または `LocalMachine\\My` に表示され、秘密鍵（認証トークン/HSM含む）を利用できること。**秘密鍵やPFXをGitHubにアップロードしない**。
3. RFC3161タイムスタンプサービスへの通信。デフォルトは `http://timestamp.digicert.com`。
4. 必要に応じて発行者の法人/個人資格審査。Azure Artifact Signingが利用可能な場合はクラウド署名も選択肢だが、Azureアカウントと証明書プロファイルの用意が必要。

## 署名実行（証明書のあるWindowsで）

```powershell
# v0.14.0 ソースのルートから（例: 管理者権限は通常不要）
.\\scripts\\build_windows.ps1
# RF送信が初期無効の状態で起動自己診断を確認
.\\dist\\ICOM_CW_AutoContest\\ICOM_CW_AutoContest.exe --self-check-out .\\self-check.json
# Windowsの証明書マネージャーでコード署名証明書のSHA-1拇印を確認する
.\\scripts\\sign_windows_release.ps1 -CertificateThumbprint '<40桁の証明書拇印>'
.\\scripts\\verify_signed_release_windows.ps1
```

`release-signed/`に **署名済みEXE入りフォルダー・署名済みZIP・SHA256SUMS.txt・build-info.json** を生成する。出力先が既にある場合は混在防止のため失敗する。署名後のEXEはSHA値が変わるため、ハッシュ一覧は署名検証後に生成する。

### 署名用トークンのある企業向け環境

既存の証明書ストアで使える場合は `-StoreLocation LocalMachine` も指定可能。SignToolがPATHにない場合は `-SignToolPath 'C:\\Program Files (x86)\\Windows Kits\\10\\bin\\10.0.xxxxx.0\\x64\\signtool.exe'` を指定。`sign /sha1`で**拇印を固定**してほかの証明書を誤選択しないようにする。

## 完了条件

- SignTool `sign /fd SHA256 /tr ... /td SHA256` が成功。
- SignTool `verify /pa /all /v` が成功。
- `Get-AuthenticodeSignature` が `Valid`、署名者の拇印一致、タイムスタンプありを返す。
- 全ファイルのハッシュ一覧を署名後に作り、独立した `verify_signed_release_windows.ps1` がすべて一致を確認。
- 配布先Windows 11（Apex One適用環境を含む）で起動確認。Apex Oneが検出した場合は**除外設定や保護無効化をせず**、実ファイルのSHAと検出名を添えて誤検知の調査依頼を行う。

## なぜGitHub Actionsの標準ホストで自動署名しないか

コード署名の秘密鍵/トークンが提供されていないため。GitHub Actionsのビルド成果物は`code_signed=false`のまま保ち、**署名済みと偽装しない**。承認済みAzure Artifact Signing等のHSM/リモート署名基盤が導入されれば、専用公開ジョブに署名・検証工程を接続できる。

## 出典

- Microsoft SignTool: https://learn.microsoft.com/windows/win32/seccrypto/signtool
- Microsoft SignTool signing: https://learn.microsoft.com/windows/win32/seccrypto/using-signtool-to-sign-a-file
- Microsoft SignTool verification: https://learn.microsoft.com/windows/win32/seccrypto/using-signtool-to-verify-a-file-signature
- Microsoft SmartScreen reputation: https://learn.microsoft.com/windows/apps/package-and-deploy/smartscreen-reputation
- Microsoft code-signing options: https://learn.microsoft.com/windows/apps/package-and-deploy/code-signing-options
- Microsoft Artifact Signing: https://learn.microsoft.com/azure/artifact-signing/quickstart
