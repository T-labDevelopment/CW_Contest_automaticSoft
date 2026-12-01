# 第三者ライセンス一次監査（SignPath Foundation申請準備）

日付：2026-12-01
対象：`CW_Contest_automaticSoft` v0.14.0 の `pyproject.toml`、`scripts/build_windows.ps1` およびDeepCWオプションの依存宣言。

**状態：パッケージ公開メタデータを使った一次監査。Windows実際の配布ZIPに同梱された全ファイルの監査は未完了。** この文書をもってSignPathの全OSS条件への適合を保証しない。

| コンポーネント | 参照版 | 用途/同梱想定 | 公開資料のライセンス情報 | 確認 |
|---|---|---|---|---|
| CW AutoContest（本体） | v0.14.0 | 本体 | MIT。ルート [LICENSE](../LICENSE) | **確認**（権利者許諾・Git記録） |
| Pythonランタイム | 3.13系 | PyInstallerでのWindows配布 | PSF License Version 2 等。実配布ファイルの各ライセンスは要確認 | **ライセンス資料確認／同梱監査未了** |
| PyInstaller | 6.22.3 | Windows EXEビルド・bootloader | GPL-2.0-or-later＋配布のための特別例外（PyPI） | **公開資料確認／bootloader条件検証要** |
| setuptools | 81.0.0 | パッケージビルド | MIT（PyPI） | **公開資料確認** |
| pyserial | 3.5 | USB CI-V仮想COM通信 | BSD License（PyPI） | **公開資料確認／実ファイル照合要** |
| sounddevice | 0.5.6 | USB Audio受信 | MIT（PyPI） | **公開資料確認／wheelのライセンス表記照合要** |
| PortAudio | sounddevice付属のライブラリ | Windowsネイティブ音声DLL | MIT/Expat（PortAudio公式） | **公開資料確認／DLLバージョン・同梱照合要** |
| NumPy | 2.5.5 | **外部**DeepCW Python実行環境 | BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0（PyPI） | **公開資料確認／個別配布表記照合要** |
| ONNX Runtime | 1.32.0 | **外部**DeepCW Python実行環境 | MIT（PyPI） | **公開資料確認／個別配布表記照合要** |
| DeepCWモデル/デコーダ | 導入元コミット未固定 | **外部**Python・ONNX（EXE非同梱） | `e04/deepcw-engine` のLICENSEはMIT。利用するモデルファイルの同一版を確認すること | **別配布のため後工程** |

## 重要な区別

- リポジトリ本体にMITを適用しても、同梱DLLや外部モデルの著作権がMITへ置き換わるわけではない。
- PyInstallerはGPL由来だが、配布を許可する特別例外がある。**これを単純なMITと表記しない**。
- NumPyの現行版はBSD-3-Clauseのみではなく、内部依存コードを含む複合SPDX表記がある。
- DeepCWのONNX推論処理は現行のWindows EXEに標準同梱していない。外部Pythonのモデル配布版を採用する際に同梱範囲・版・SHA-256を再監査する。
- SignPath Foundationは**署名対象のビルド元が追跡可能で、同梱するすべてのコンポーネントがOSS条件を満たすこと**を求める。発行対象のWindowsポータブルZIPを展開してライセンス一覧を作成する作業はまだ実施していない。
- 依存パッケージに含まれる他の推移的依存（例：cffi、pycparser、altgraph、packaging、pyinstaller-hooks-contrib 等）も、**Windowsビルドで固定した実バージョン**を抽出して監査すること。名前だけで同梱を断定しない。
- メタデータ確認であっても、著作権帰属表示のコピーやNOTICEファイルの作成は未完了。署名・リリース前の必須作業として残す。

## 確認に使った公開資料

- Python: https://docs.python.org/3.13/license.html
- PyInstaller 6.22.3: https://pypi.org/project/pyinstaller/6.22.3/
- setuptools 81.0.0: https://pypi.org/project/setuptools/81.0.0/
- pyserial 3.5: https://pypi.org/project/pyserial/3.5/
- sounddevice 0.5.6: https://pypi.org/project/sounddevice/0.5.6/
- PortAudio: https://portaudio.com/license.html
- NumPy 2.5.5: https://pypi.org/project/numpy/2.5.5/
- ONNX Runtime 1.32.0: https://pypi.org/project/onnxruntime/1.32.0/
- DeepCW: https://github.com/e04/deepcw-engine
- SignPath Foundation: https://signpath.org/terms.html

## 残作業

1. v0.14.0の**実Windows成果物**を調べ、同梱バイナリ/ファイル名/対応パッケージのSBOMとライセンス帰属を生成する。
2. 配布対象に必要な第三者のライセンス原文・NOTICEを同梱する。
3. GitHub Actionsのビルド依存を再現可能な形で固定し、公開Release/タグを検証する。
4. 完了まで「SignPath申請要件を全部満たした」「署名済み」と宣言しない。
