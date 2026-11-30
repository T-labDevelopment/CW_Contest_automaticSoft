from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from cwcontest.deepcw_bridge import DeepCWConfig, DeepCWUnavailable, decode_wav_deepcw

class DeepCWBridgeTests(unittest.TestCase):
    def setUp(self):
        self.t=tempfile.TemporaryDirectory();self.addCleanup(self.t.cleanup)
        self.p=Path(self.t.name)
        for name in ("python.exe","decode_morse.py","model.onnx","example.wav"):
            (self.p/name).touch()
        (self.p/"model.onnx.json").write_text('{"sample_rate":3200,"chars":["A","B"]}',encoding="utf-8")
        self.cfg=DeepCWConfig(self.p/"python.exe",self.p/"decode_morse.py",self.p/"model.onnx",self.p/"model.onnx.json")

    def test_invocation_uses_argument_list_and_returns_candidates(self):
        run=Mock(return_value=SimpleNamespace(returncode=0,stdout="JA1AAA 7K2BBB\n",stderr=""))
        result=decode_wav_deepcw(self.p/"example.wav",self.cfg,run=run)
        self.assertEqual(result.text,"JA1AAA 7K2BBB")
        self.assertEqual(result.origin,"DeepCW WAV / 未確認候補")
        args=run.call_args.args[0]
        self.assertIn("--metadata",args)
        self.assertIn("--wav",args)
        self.assertNotIsInstance(args,str)

    def test_invalid_metadata_rejected_without_process(self):
        (self.p/"model.onnx.json").write_text('{}')
        with self.assertRaises(DeepCWUnavailable):
            decode_wav_deepcw(self.p/"example.wav",self.cfg,run=Mock())

    def test_nonzero_exit_is_failure(self):
        with self.assertRaises(DeepCWUnavailable):
            decode_wav_deepcw(self.p/"example.wav",self.cfg,
                 run=Mock(return_value=SimpleNamespace(returncode=3,stdout="",stderr="some error")))

    def test_blank_transcription_is_failure(self):
        with self.assertRaises(DeepCWUnavailable):
            decode_wav_deepcw(self.p/"example.wav",self.cfg,
                 run=Mock(return_value=SimpleNamespace(returncode=0,stdout="",stderr="")))

if __name__=="__main__":unittest.main()
