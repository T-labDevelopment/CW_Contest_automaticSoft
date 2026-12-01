"""Static regression checks for the non-self-extracting distribution contract.

These tests verify packaging configuration, not anti-malware product behavior.
"""
from pathlib import Path
import unittest

PROJECT = Path(__file__).resolve().parents[1]


class PortableDistributionTests(unittest.TestCase):
    def test_build_is_folder_without_upx_or_onefile(self):
        build = (PROJECT / 'scripts' / 'build_windows.ps1').read_text(encoding='utf-8')
        self.assertIn('--onedir --noupx', build)
        self.assertNotIn(' --onefile ', build)
        self.assertIn('dist\\ICOM_CW_AutoContest', build)
        self.assertIn('--add-data "scripts/deepcw_stream_worker.py;scripts"', build)

    def test_windows_workflow_checks_fail_closed_and_complete_folder(self):
        workflow = (PROJECT / '.github' / 'workflows' / 'windows-build-v0131.yml').read_text(encoding='utf-8')
        self.assertIn('transmitter_enabled', workflow)
        self.assertIn('automatic_rf_transmission = $false', workflow)
        self.assertIn('Compress-Archive -Path $folder', workflow)
        self.assertIn('SHA256SUMS.txt', workflow)

    def test_python_source_launch_uses_separate_venv(self):
        launcher = (PROJECT / 'scripts' / 'run_from_source_windows.ps1').read_text(encoding='utf-8')
        self.assertIn('py -3.13 -m venv', launcher)
        self.assertIn("'setuptools==81.0.0'", launcher)
        self.assertIn('sounddevice==0.5.6', (PROJECT / 'pyproject.toml').read_text(encoding='utf-8'))
        self.assertNotIn('Set-MpPreference', launcher)

    def test_old_onefile_workflow_is_not_targeted(self):
        workflow = (PROJECT / '.github' / 'workflows' / 'windows-build-v013.yml').read_text(encoding='utf-8')
        self.assertNotIn('work/windows-standard-validation-v0.13.1', workflow)

if __name__ == '__main__':
    unittest.main()
