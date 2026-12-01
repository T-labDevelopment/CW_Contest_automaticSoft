# Code signing policy / コード署名ポリシー

最終更新: 2026-12-01

> **準備中・未承認・未署名**。SignPath Foundationへの申請準備資料です。現時点の配布バイナリに、SignPath Foundationによる署名が付いていることを意味しません。

## 署名サービスと公開状態

申請予定: **SignPath Foundation 無償オープンソース向けコード署名**。

申請が承認され、実際に署名済み配布を開始した場合の公式表記:

> Free code signing provided by SignPath.io, certificate by SignPath Foundation.

この表記は申請に必要な計画の説明であり、現時点で受給・承認・署名実施済みであるとの表明ではありません。

- ソース: https://github.com/T-labDevelopment/CW_Contest_automaticSoft
- 配布候補: https://github.com/T-labDevelopment/CW_Contest_automaticSoft/releases
- 現状: v0.14.0の開発用Windows x64フォルダー型EXE（PyInstaller `--onedir --noupx`）は **未署名**。本体のMITライセンスは `LICENSE` に掲載済みですが、正式GitHub Releaseと第三者依存物のライセンス監査はまだ必要です。
- 署名対象案: CIでビルドされた `ICOM_CW_AutoContest.exe` のみ。他プロジェクトのDLL/EXEや外部DeepCWエンジンを、本プロジェクト名義で再署名しません。
- Windows署名検証: PowerShell `Get-AuthenticodeSignature`、署名元とタイムスタンプの検証、SHA-256一覧照合を必須とします。
- 配布形式: ZIP内に `ICOM_CW_AutoContest/` のフォルダー全体（EXEと依存ファイル）を含めます。自己展開型EXE・UPX圧縮は使いません。

## SignPathの役割（**申請前の案・担当者の最終承認待ち**）

リポジトリ所有者: [T-labDevelopment](https://github.com/T-labDevelopment)（GitHub上のユーザーアカウント）。

- **Authors / Committers**: リポジトリ所有者と、所有者が書き込み権限を与えた開発担当者。
- **Reviewers**: リポジトリ所有者。外部からのPull Requestは統合前に内容を確認し、特にCI・依存ライブラリ・ビルドスクリプトの変更を点検します。
- **Approvers**: リポジトリ所有者。各公開リリースの署名要求を個別に承認します。

上記は実際の署名権限設定をまだ反映したものではありません。申請者はGitHub/SignPathで担当者・MFA・権限を確認した上で確定します。mainへの無断統合やリリースの自動署名を行いません。

## ビルド元の証明とリリース承認

1. ソース・依存バージョン・ビルドスクリプト・GitコミットSHAを公開リポジトリで固定します。
2. GitHub-hosted Windowsランナー上で単体・GUIテストとフォルダー型ビルドを実行し、署名対象をGitHub Actionsのartifactとして保存します。
3. SignPathのTrusted Build System (GitHub.com) で生成元を照合します。署名要求にはSignPathの承認済みProject/Policy/Artifact Configurationを使用します。
4. **毎回、署名承認者が手動で確認・承認**します。未承認バイナリを署名済みとして公開しません。
5. 署名後に署名者・タイムスタンプ・EXEハッシュを再検証し、公開版のタグ、コミット、バージョン、配布ZIPを紐付けます。
6. GitHub ActionsのSignPath APIトークンはGitHub Secrets等に保持し、ソースへ埋め込みません。公開CA証明書の秘密鍵を自前で生成・保存する運用は行いません。
7. リリース用ブランチ・タグの保護ルール、GitHub Appの許可、署名Policyは申請・承認後に設定します。完了までは署名ジョブを有効にしません。

## Privacy / プライバシー・セキュリティ

- 現行パイロットの目的は、Windows上でICOMのUSB音声・CI-V、CW復号、コンテスト交信模擬、ローカルSQLite/ファイルによるログ作成を行うことです。クラウド接続を必須条件にしていません。
- 無線機からの受信音声、コールサイン、交信記録、設定、診断ログにはユーザーの運用データが含まれ得ます。保存場所と共有方法を事前に説明し、公開配布前にネットワーク転送・使用ライブラリ・ログの取り扱いをソース監査します。
- **外部への自動送信がないことを全コードについて監査済みとするのは現時点では不可**。署名申請前の未完了検証事項です。外部送信機能が追加された場合はユーザー指定先のみ・明示的許可・プライバシー表示の条件を整えます。
- 本体はポータブル構成で、インストーラーによるシステム構成変更を行わないことを目標とします。削除時は配布フォルダーとアプリ管理下の保存データを利用者の判断で消去する手順を公開します。
- 以前のTrend Micro Apex One検出の原因は未確定です。署名を検知回避策として扱わず、検出ログとSHA-256を使って正規の誤検知調査を行います。Windowsセキュリティ製品の無効化や除外登録は要求しません。

## ライセンスと依存関係

- **プロジェクト本体の公開ライセンスはMITです（[LICENSE](../LICENSE)）。** 2026-12-01に権利者の許諾に基づき追加しました。これは第三者の同梱物・モデルの利用許諾を代替しないため、SignPath申請の全条件を満たしたとはまだ主張しません。
- 組み込むPyInstaller、pyserial、sounddevice、Pythonランタイム関連、外部DeepCW/ONNXの依存関係と配布物のライセンス・第三者への帰属表記を、申請前に一覧化して照合します。
- DeepCWのONNXモデルは現在のEXEに同梱されていません。将来の同梱時はモデルと同梱物のライセンスを別途確認します。

## 不正・安全性報告

署名済み配布物の完全性や悪意ある動作が疑われる場合、[GitHub Issues](https://github.com/T-labDevelopment/CW_Contest_automaticSoft/issues) から公開可能な範囲で報告できます。個人情報や鍵、未公開の脆弱性情報はIssuesに掲載しないでください。適切な非公開報告窓口は公開配布前に確定します。

## 公式根拠

- https://signpath.org/terms
- https://signpath.org/apply
- https://docs.signpath.io/trusted-build-systems/github
- https://learn.microsoft.com/windows/apps/package-and-deploy/code-signing-options

**このポリシーは申請準備用の草案です。申請・受給・署名の実施記録とは別に管理します。**
