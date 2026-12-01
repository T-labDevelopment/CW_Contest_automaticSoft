# SignPath Foundation 無料署名 申請準備・不足条件一覧

監査基準日: 2026-12-01
対象: https://github.com/T-labDevelopment/CW_Contest_automaticSoft
基準: `work/windows-authenticode-signing` (CW AutoContest v0.14.0)
**申請はまだ実施していません。無償の署名証明書も発行・使用されていません。**

## 条件確認（推測と実績を区別）

| SignPathの要求 | 状態 | 根拠／次の処理 |
|---|---|---|
| 公開ソースリポジトリ | 確認済 | GitHub public、所有者 T-labDevelopment |
| プロジェクト本体のOSI承認OSSライセンス | **完了（作業ブランチ）** | 権利者がMITを許諾し、ルート `LICENSE` と `pyproject.toml` にMITを明記。正式申請前に申請用公開ブランチへ反映すること |
| すべての同梱物のライセンス適合 | **一次監査済み／実配布物は未検証** | [第三者ライセンス一次監査](THIRD_PARTY_LICENSE_PRELIMINARY_AUDIT_2026-12-01.md)を追加。Windows配布ZIPの全ファイル監査・第三者NOTICEは未完了 |
| マルウェア/PUPなし | **未検証** | コード審査と実ファイル検証が必要。Trend Micro Apex Oneの先行検出も調査対象 |
| 継続保守中 | リポジトリの開発履歴あり | 安定リリースと保守窓口の公開が必要 |
| 対象形式の既存リリース | **未確認** | 実GitHub Releasesでv0.14.0 onedir ZIPを公開・確認してから申請（未署名と明示） |
| ダウンロード先での製品説明 | READMEに開発目的あり | Release Notesに機能・未実装・USB条件・署名状態・Code signing policyリンクを明記 |
| Code signing policy | **草案作成** | [CODE_SIGNING_POLICY.md](CODE_SIGNING_POLICY.md)。署名担当/プライバシーの実確認待ち |
| 開発/レビュー/承認者のMFA | **未確認** | GitHub と SignPath のMFA状態は所有者が確認 |
| 毎回の署名要求の手動承認 | 設計のみ | SignPath側でApprover設定後に有効化 |
| 署名対象のWindowsメタデータ | **未検証** | EXEのProductName/ProductVersion/FileVersionを統一し、SignPath Artifact Configurationで制限 |
| 信頼されたビルド元 | GitHub Actions使用 | 署名対象はGitHub-hosted runner作成artifactだけに限定。正式署名ワークフローは未接続 |
| SignPath申請の承認 | **未申請** | https://signpath.org/apply から本人が送信。承認の保証なし |

## 申請に使用する情報（入力ドラフト）

- **Project name:** CW AutoContest
- **Repository URL:** https://github.com/T-labDevelopment/CW_Contest_automaticSoft
- **Release/download URL:** https://github.com/T-labDevelopment/CW_Contest_automaticSoft/releases (正式版未確認)
- **Code signing policy:** https://github.com/T-labDevelopment/CW_Contest_automaticSoft/blob/work/signpath-foundation-application-prep/docs/CODE_SIGNING_POLICY.md (申請提出には承認後に公開ブランチへ反映する必要がある)
- **License:** MIT（2026 T-labDevelopment、ルート `LICENSE` を登録済み／第三者依存物は別途監査）
- **Maintainer/Owner:** https://github.com/T-labDevelopment
- **Contact email:** 申請者が入力。GitHubの文書に個人メールを書き込む必要なし
- **Source archive/reproducibility:** タグ付きGit SHA、Windows GitHub Actionsのビルドとテストを対応づける
- **Status:** developing; offline pilot without actual automatic RF transmission

英語説明案（実装済みの範囲のみ）:

> CW AutoContest is an open-source Windows desktop pilot for ICOM amateur radios connected through USB Audio and CI-V. It provides CW receive analysis, offline contest QSO simulations in RUN and S&P modes, operator-configurable contest exchanges, local SQLite records, and import-oriented exports for established contest loggers. The pilot's automatic RF transmission is disabled. Our Windows x64 portable build uses PyInstaller's one-directory mode and is produced by GitHub Actions. The project seeks SignPath Foundation's free code signing for official releases, subject to license, dependency and security review.

## 申請前に行う作業順序

1. **完了（作業ブランチ）:** 権利者の明示許諾に基づきMITを適用し、ルート `LICENSE` と `pyproject.toml` に記載。申請前にはレビューを経て公開基準ブランチ・タグへの反映を確認。
2. Python/PyInstaller/pyserial/sounddevice/PortAudio/DeepCW等の一次監査表を作成済み。引き続き実Windows配布物の全DLL・推移的依存を調べ、NOTICE/SBOMを用意。
3. GitHub権限・MFA・Authors/Reviewers/Approversと署名用承認手順を確認して公開ポリシーを確定。
4. GitHub Actionsの成果物をオープンなリリースタグにひも付け、リリースノート・SHA-256・未署名である旨を掲載。現行のWindows検証配布がApex Oneで検出される場合は検出名とハッシュで正規に調査。
5. 署名予定のEXEにProductName=ICOM CW AutoContest等のファイルメタデータを確定し、SignPath Artifact Configurationと整合を確認。
6. https://signpath.org/apply で申請者がフォームを送信（申請前に現行条項を再確認）。申請成功を自動的に前提にしない。
7. 承認された場合のみSignPath GitHub App/Trusted Build System/Project/Signing Policyを設定し、GitHub ActionsでAPIトークンをSecretに登録。SignPathの `signpath/github-action-submit-signing-request@v3` は承認後に有効化。
8. 手動承認→SignPath署名→Authenticodeの署名者/タイムスタンプ検証→署名後SHA-256発行→GitHub Releaseに配布物掲載。

## SignPath連携の技術上の注意

- `sign_windows_release.ps1` は**自前のCA発行証明書ストア**で署名する独立したルート。SignPath Foundation版は証明書を渡さず、CI作成のGitHub artifactをサービス側で署名する**別ルート**です。既存PowerShellへ無理に組み込まず併用・切り分けする。
- GitHub-hosted runner、GitHub Actions artifact、SignPath GitHub Appが公式のTrusted Build System連携に必要。署名キーやAPI tokenをGit管理しない。
- ルート `LICENSE` にMITを適用済み。ただし、第三者依存物の適合、リリース公開、MFA/役割確認などSignPathの全条件を満たすことは未確認。
- 自己署名は一般PCでの信頼獲得にならない。SignPathの申請承認とApex Oneの検出解消は別の問題。
- 現状の`work/*`開発ブランチを自動署名・公開する設定はしない。レビュー済みタグだけを署名対象とする。

## 公式資料

- https://signpath.org/terms
- https://signpath.org/apply
- https://docs.signpath.io/trusted-build-systems/github
- https://learn.microsoft.com/windows/apps/package-and-deploy/code-signing-options

この文書の状態は「申請準備資料」です。MITの正式な許諾・作業ブランチへの反映は完了しましたが、署名申請・サービス開通・Windows実機署名検証は未完了です。
