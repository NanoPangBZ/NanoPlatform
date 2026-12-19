"""Realtime inference and UI checks with synthetic frames, never desktop capture."""

import ctypes
from ctypes import wintypes
from pathlib import Path
import queue
import sys
import tempfile
import threading
import time
import tkinter as tk
from tkinter import ttk
import unittest
from unittest.mock import patch

import numpy as np
import torch

from realtime import CaptureWorker, FrameEstimator, LiveWindow, exclude_from_capture, lowpass_rows


class ConstantModel(torch.nn.Module):
    def forward(self, pair, dt):
        return pair.new_tensor([[.5, -.25]]) + dt * 0


class RealtimeTests(unittest.TestCase):
    def setUp(self):
        self.frame = np.full((480, 640, 3), 160, np.uint8)

    def test_lowpass_actual_timing_strength_and_gaps(self):
        rows = [{'timestamp': t, 'horizontal': x, 'vertical': -x}
                for t, x in [(0, 0), (.1, 10), (.3, 10)]]
        slow = lowpass_rows(rows, .5)
        fast = lowpass_rows(rows, 2)
        self.assertGreater(fast[1]['horizontal'], slow[1]['horizontal'])
        self.assertAlmostEqual(slow[2]['horizontal'], 10 * (1 - np.exp(-2 * np.pi * .5 * .3)))
        self.assertAlmostEqual(slow[2]['magnitude'], np.hypot(slow[2]['horizontal'], slow[2]['vertical']))
        self.assertEqual(rows[1]['horizontal'], 10)
        rows.extend([{'timestamp': .4, 'horizontal': None, 'vertical': None},
                     {'timestamp': .5, 'horizontal': 20, 'vertical': 0},
                     {'timestamp': 3, 'horizontal': -5, 'vertical': 0}])
        result = lowpass_rows(rows, .5)
        self.assertIsNone(result[3]['magnitude'])
        self.assertEqual(result[4]['horizontal'], 20)
        self.assertEqual(result[5]['horizontal'], -5)

    def test_preprocessing_units_timing_and_scope_gaps(self):
        class InspectModel(ConstantModel):
            def forward(model, pair, dt):
                self.assertEqual(tuple(pair.shape), (1, 2, 96, 160))
                self.assertAlmostEqual(float(dt[0, 0]), .8, places=4)
                return super(InspectModel, model).forward(pair, dt)
        estimator = FrameEstimator(InspectModel(), supported_dt=(80, 250))
        with patch('realtime.has_scope', return_value=False):
            self.assertIsNone(estimator.update(self.frame, 1)['horizontal'])
            result = estimator.update(self.frame, 1.16)
        self.assertAlmostEqual(result['horizontal'], 32)
        self.assertAlmostEqual(result['vertical'], -20)
        self.assertTrue(result['input_ok'])
        self.assertAlmostEqual(result['dt_ms'], 160)
        with patch('realtime.has_scope', return_value=True):
            self.assertIsNone(estimator.update(self.frame, 1.32)['horizontal'])

    def test_long_pause_reset_and_out_of_domain_timing(self):
        estimator = FrameEstimator(ConstantModel(), supported_dt=(80, 250))
        with patch('realtime.has_scope', return_value=False):
            estimator.update(self.frame, 0)
            result = estimator.update(self.frame, .02)
            self.assertIsNotNone(result['horizontal'])
            self.assertFalse(result['input_ok'])
            self.assertIsNone(estimator.update(self.frame, 3)['horizontal'])
            estimator.reset()
            self.assertIsNone(estimator.update(self.frame, 3.16)['horizontal'])

    def test_worker_releases_camera_on_stop_and_errors(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'model.ts'
            model = torch.jit.trace(ConstantModel(), (torch.zeros(1, 2, 96, 160), torch.ones(1, 1)))
            model.save(str(path))
            frame = self.frame
            class Camera:
                width, height = 640, 480
                released = False
                def grab(self, **_): return frame
                def release(self): self.released = True
            camera = Camera()
            worker = CaptureWorker(path, (0, 0, 640, 480), 30, (640, 480), camera_factory=lambda **_: camera)
            worker.start()
            first = worker.messages.get(timeout=5)
            self.assertNotIn('error', first)
            self.assertTrue(worker.stop())
            self.assertTrue(camera.released)
            camera = Camera()
            worker = CaptureWorker(path, (0, 0, 640, 480), 30, (800, 600), camera_factory=lambda **_: camera)
            worker.start()
            self.assertIn('error', worker.messages.get(timeout=5))
            self.assertTrue(worker.stop())
            self.assertTrue(camera.released)

    def test_window_waveforms_pause_and_resume(self):
        class Worker:
            fps, region = 6, (0, 0, 640, 480)
            paused = threading.Event()
            reset_requested = threading.Event()
            messages = queue.Queue()
            def stop(self): return True
        root = tk.Tk()
        root.withdraw()
        app = LiveWindow(root, tk, ttk, Worker(), 'Synthetic test model')
        app.history.extend([{'timestamp': 1 + i * .16, 'horizontal': float(i), 'vertical': -float(i),
                             'magnitude': float(i * 2), 'input_ok': True} for i in range(3)])
        app.draw()
        self.assertTrue(app.canvas.find_withtag('wave'))
        self.assertTrue(app.filtered_canvas.find_withtag('wave'))
        before = app.filtered_canvas.coords(app.filtered_canvas.find_withtag('wave')[-1])
        app.cutoff.set(.1)
        app.filter_changed()
        after = app.filtered_canvas.coords(app.filtered_canvas.find_withtag('wave')[-1])
        self.assertNotEqual(before, after)
        app.pause()
        self.assertTrue(app.worker.paused.is_set())
        app.pause()
        self.assertTrue(app.worker.reset_requested.is_set())
        self.assertFalse(app.worker.paused.is_set())
        app.clear()
        self.assertFalse(app.history)
        self.assertFalse(app.filtered_canvas.find_withtag('wave'))
        app.close()

    @unittest.skipUnless(sys.platform == 'win32', 'Windows window property')
    def test_viewer_window_is_excluded_from_its_own_capture(self):
        root = tk.Tk()
        root.withdraw()
        try:
            hwnd = exclude_from_capture(root)
            api = ctypes.windll.user32.GetWindowDisplayAffinity
            api.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
            api.restype = wintypes.BOOL
            affinity = wintypes.DWORD()
            self.assertTrue(api(hwnd, ctypes.byref(affinity)))
            self.assertEqual(affinity.value, 0x11)
        finally:
            root.destroy()


if __name__ == '__main__':
    torch.set_num_threads(2)
    unittest.main()
