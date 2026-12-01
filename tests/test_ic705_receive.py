import unittest
from queue import Queue
from unittest.mock import patch

from cwcontest.ic705_receive import (
    IC705_ADDRESS, IC705ProbeMonitor, READS, decode_decimal_bcd_0255,
    read_ic705_snapshot,
)
from cwcontest.ic7300 import CIVError, IC7300, make_frame
from cwcontest.ic705_pilot_gui import choose_port_a


class Fake705Wire:
    def __init__(self, *, id_code=0xA4, broken=None):
        self.writes = []
        self.pending = bytearray()
        self.id_code = id_code
        self.broken = broken

    def write(self, frame):
        self.writes.append(frame)
        command = frame[4:-1]
        data = {
            b'\x19\x00': b'\x19\x00' + bytes([self.id_code]),
            b'\x03': b'\x03\x00\x00\x10\x07\x00',
            b'\x04': b'\x04\x03\x01',
            b'\x15\x02': b'\x15\x02\x01\x20',
            b'\x14\x09': b'\x14\x09\x01\x28',
            b'\x14\x0c': b'\x14\x0c\x00\x80',
            b'\x14\x0a': b'\x14\x0a\x02\x00',
            b'\x16\x47': b'\x16\x47\x00',
            b'\x1c\x00': b'\x1c\x00\x00',
        }.get(command, b'\xfa')
        if command == self.broken:
            data = b'\xfa'
        self.pending.extend(frame)
        self.pending.extend(make_frame(data, destination=0xE0, source=self.id_code))
        return len(frame)

    def read(self, size=1):
        piece = bytes(self.pending[:size])
        del self.pending[:size]
        return piece

    def close(self):
        pass


class TestIC705ReadOnly(unittest.TestCase):
    def test_factory_id_and_all_read_commands(self):
        wire = Fake705Wire()
        rig = IC7300(wire, timeout_s=.02, radio_address=IC705_ADDRESS)
        self.assertEqual(rig.read_transceiver_id(), 0xA4)
        result = read_ic705_snapshot(rig)
        self.assertEqual(result.frequency_hz, 7_100_000)
        self.assertEqual(result.mode, 'CW')
        self.assertEqual(result.s_meter_raw, 120)
        self.assertEqual(result.cw_pitch_raw, 128)
        self.assertEqual(result.cw_pitch_approx_hz, 600)
        self.assertEqual(result.key_speed_raw, 80)
        self.assertEqual(result.rf_setting_raw, 200)
        self.assertEqual(result.tx_status, 0)
        allowed = {b'\x19\x00', b'\x03', b'\x04', *READS.values()}
        self.assertEqual({x[4:-1] for x in wire.writes}, allowed)
        self.assertEqual(result.warnings, ())

    def test_bad_optional_does_not_disable_frequency(self):
        wire = Fake705Wire(broken=b'\x15\x02')
        rig = IC7300(wire, timeout_s=.01, radio_address=0xA4)
        got = read_ic705_snapshot(rig)
        self.assertEqual(got.frequency_hz, 7_100_000)
        self.assertIsNone(got.s_meter_raw)
        self.assertTrue(any('s_meter' in m for m in got.warnings))

    def test_bcd_is_decimal_big_endian(self):
        self.assertEqual(decode_decimal_bcd_0255(b'\x00\x00'), 0)
        self.assertEqual(decode_decimal_bcd_0255(b'\x02\x55'), 255)
        self.assertEqual(decode_decimal_bcd_0255(b'\x01\x20'), 120)
        for invalid in (b'\x0a\x00', b'\x02\x56', b'\x01'):
            with self.assertRaises(CIVError):
                decode_decimal_bcd_0255(invalid)

    def test_monitor_identifies_ic705_and_stops(self):
        wire = Fake705Wire()
        monitor = IC705ProbeMonitor('COM12', Queue(), interval=0.5,
                                    opener=lambda *args, **kwargs: IC7300(wire, timeout_s=.02, radio_address=0xA4))
        monitor.start()
        self.assertEqual(monitor.events.get(timeout=1).kind, 'identified')
        sample = monitor.events.get(timeout=1)
        monitor.stop(); monitor.thread.join(timeout=2)
        self.assertEqual(sample.kind, 'snapshot')
        self.assertEqual(sample.snapshot.mode, 'CW')
        self.assertFalse(monitor.thread.is_alive())

    def test_monitor_rejects_wrong_id_without_followup_reads(self):
        wire = Fake705Wire(id_code=0x94)
        monitor = IC705ProbeMonitor('COM12', Queue(), opener=lambda *a, **k: IC7300(wire, timeout_s=.02, radio_address=0xA4))
        monitor.start()
        self.assertEqual(monitor.events.get(timeout=2).kind, 'error')
        monitor.stop(); monitor.thread.join(timeout=2)
        self.assertEqual([x[4:-1] for x in wire.writes], [b'\x19\x00'])

    def test_serial_port_a_selection_avoids_b(self):
        self.assertEqual(choose_port_a([('COM3', 'IC-705 Serial Port B'),
                                        ('COM4', 'IC-705 Serial Port A (CI-V)')]), 'COM4')
        self.assertEqual(choose_port_a([('COM3','USB Serial Port')]), '')
        self.assertEqual(choose_port_a([('COM4', 'IC-705 Serial Port A (CI-V)'),
                                        ('COM5', 'IC-705 Serial Port A (CI-V)')]), '')

    def test_invalid_port_and_baud_fail_without_touching_hardware(self):
        for bad in ('', 'COM', 'USB0', 'COM-1'):
            with self.assertRaises(ValueError):
                IC705ProbeMonitor(bad, Queue())
        with self.assertRaises(ValueError):
            IC705ProbeMonitor('COM4', Queue(), baud=800)
        with self.assertRaises(ValueError):
            IC705ProbeMonitor('COM4', Queue(), address=0xE0)

if __name__ == '__main__':
    unittest.main()
