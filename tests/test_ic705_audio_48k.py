import math
from array import array
from pathlib import Path
import tempfile
import unittest
import wave

from cwcontest.audio_usb import DecimatePCM48To16, convert_wav_48k_to_16k
from cwcontest.audio_cw import decode_wav
from cwcontest.receive_monitor import pcm_level_dbfs


class ResampleTests(unittest.TestCase):
    def test_equal_output_across_variable_block_sizes(self):
        samples = array('h', (round(16000 * math.sin(2 * math.pi * 700 * i / 48000))
                              for i in range(48000)))
        raw = samples.tobytes()
        a = DecimatePCM48To16().feed(raw)
        engine = DecimatePCM48To16()
        chunks = [raw[:2048*2], raw[2048*2:2345*2], raw[2345*2:8001*2], raw[8001*2:]]
        b = b''.join(engine.feed(x) for x in chunks)
        self.assertEqual(a, b)
        self.assertEqual(len(a), 16000 * 2)

    def test_700hz_energy_survives_48_to_16(self):
        raw = array('h', (round(15000 * math.sin(2 * math.pi * 700 * i / 48000))
                          for i in range(48000))).tobytes()
        filtered = array('h')
        filtered.frombytes(DecimatePCM48To16().feed(raw))
        self.assertGreater(max(filtered), 12000)
        self.assertLess(min(filtered), -12000)

    def test_wav_convert_keeps_16k_and_pcm(self):
        with tempfile.TemporaryDirectory() as root:
            source, dest = Path(root) / '48.wav', Path(root) / '16.wav'
            raw = array('h', (round(12000*math.sin(2*math.pi*700*i/48000))
                              for i in range(24000))).tobytes()
            with wave.open(str(source), 'wb') as w:
                w.setnchannels(1);w.setsampwidth(2);w.setframerate(48000)
                w.writeframes(raw)
            convert_wav_48k_to_16k(str(source), str(dest))
            with wave.open(str(dest), 'rb') as w:
                self.assertEqual(w.getframerate(), 16000)
                self.assertEqual(w.getnframes(), 8000)
                self.assertEqual(w.getnchannels(), 1)

    def test_audio_level_indicator(self):
        self.assertEqual(pcm_level_dbfs(array('h')), -120.0)
        self.assertEqual(pcm_level_dbfs(array('h', [0] * 100)), -120.0)
        dbfs = pcm_level_dbfs(array('h', [16384, -16384] * 40))
        self.assertAlmostEqual(dbfs, -6.0, delta=0.1)

    def test_invalid_odd_bytes_fail(self):
        with self.assertRaises(ValueError):
            DecimatePCM48To16().feed(b'\x00')


if __name__ == '__main__': unittest.main()
