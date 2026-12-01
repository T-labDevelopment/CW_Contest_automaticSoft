"""Static cross-platform checks for the Windows code-signing release safety boundary."""
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]


class WindowsSigningWorkflowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sign = (ROOT / 'scripts/sign_windows_release.ps1').read_text(encoding='utf-8')
        cls.verify = (ROOT / 'scripts/verify_signed_release_windows.ps1').read_text(encoding='utf-8')
        cls.workflow = (ROOT / '.github/workflows/windows-build-v014.yml').read_text(encoding='utf-8')
        cls.doc = (ROOT / 'docs/WINDOWS_AUTHENTICODE_SIGNING.md').read_text(encoding='utf-8')

    def test_sign_requires_certificate_thumbprint_in_local_store(self):
        self.assertIn('[Parameter(Mandatory = $true)][string]$CertificateThumbprint', self.sign)
        self.assertIn('Cert:\\$StoreLocation\\My\\$thumbprint', self.sign)
        self.assertIn('HasPrivateKey', self.sign)
        self.assertIn('1.3.6.1.5.5.7.3.3', self.sign)

    def test_sign_refuses_self_signed_and_stale_destinations(self):
        self.assertIn('$cert.Subject -eq $cert.Issuer', self.sign)
        self.assertIn('Destination already exists', self.sign)

    def test_signtool_hash_timestamp_and_authenticode_policy(self):
        for part in ('/sha1', '/fd', "'SHA256'", '/tr', '/td', "'verify' '/pa' '/all' '/v'"):
            self.assertIn(part, self.sign)
        self.assertIn('TimeStamperCertificate', self.sign)
        self.assertIn("$signature.Status -ne 'Valid'", self.sign)

    def test_signed_status_set_only_after_verification(self):
        pos_verify = self.sign.index("& $signTool 'verify'")
        pos_signed = self.sign.index('code_signed = $true')
        self.assertGreater(pos_signed, pos_verify)
        self.assertIn('code_signed = $false', self.workflow)

    def test_unsigned_preview_is_not_marked_signed(self):
        self.assertIn('code_signed = $false', self.workflow)
        self.assertIn('automatic_rf_transmission = $false', self.workflow)

    def test_verify_requires_signature_and_hashes(self):
        for part in ('Get-AuthenticodeSignature', 'TimeStamperCertificate', 'SHA256SUMS.txt', 'Get-FileHash', 'code_signed -ne $true'):
            self.assertIn(part, self.verify)

    def test_no_keys_in_repo_and_no_antivirus_bypass(self):
        gitignore = (ROOT / '.gitignore').read_text(encoding='utf-8')
        for secret_glob in ('*.pfx', '*.p12', '*.key', 'release-signed/'):
            self.assertIn(secret_glob, gitignore)
        for source in (self.sign, self.verify):
            self.assertNotIn('Set-MpPreference', source)
            self.assertNotIn('DisableRealtimeMonitoring', source)
        self.assertIn('Apex One', self.doc)
        readiness = (ROOT / '.github/workflows/windows-authenticode-readiness.yml').read_text(encoding='utf-8')
        self.assertIn('refuses missing certificate', readiness)
        self.assertIn('No signing key or signed artifact', readiness)
        self.assertNotIn('secrets.', readiness)


if __name__ == '__main__':
    unittest.main()

