import sys
import unittest
from unittest.mock import MagicMock, patch

import numpy as np

from agent.audio import microphone
from agent.models import default_backend, gemma_files, whisper_files
from agent.playback import Playback
from agent.sdk import Gemma, Handle, Speech
from main import parse


class DesktopTests(unittest.TestCase):
    def test_defaults(self):
        for platform in ('darwin', 'win32', 'linux'):
            with patch.object(sys, 'platform', platform), patch('agent.models.Path.glob', return_value=[]):
                cfg = parse([])
                self.assertEqual((cfg.mode, cfg.llm, cfg.speech, cfg.voice), ('voiceagent', 'cpu', 'cpu', 'cpu'))
        with patch.object(sys, 'platform', 'linux'), patch('agent.models.Path.glob', return_value=['adapter']):
            self.assertEqual(default_backend(), 'neuron')

    def test_cpu_model_paths(self):
        cfg = parse(['--backend', 'cpu', '--gemma', 'e4b', '--whisper', 'large-v3-turbo'])
        self.assertTrue(cfg.speak)
        self.assertEqual(whisper_files('large-v3-turbo')[-1], 'encoder_turbo_weights.opt.pb')
        self.assertEqual(len(whisper_files('large-v3')), 4)
        for size in ('e2b', 'e4b'):
            self.assertEqual(gemma_files(size)['mtp'], f'gemma-4-{size.upper()}-it-qat-Q4_0.gguf')
        with patch('agent.sdk.model_path', side_effect=lambda p: p.name):
            speech, llm = MagicMock(), MagicMock()
            Speech.open(speech, cfg, lambda _: 0)
            speech.call.assert_any_call('OpenModelFileA', 'encoder_turbo.opt.onnx', 'decoder_turbo_fix_kv_cache.opt.onnx', 5)
            Gemma.open(llm, cfg)
            llm.select_cpu.assert_called_once()
            llm.call.assert_any_call('OpenMultimodalProjectorFileA', 'gemma-4-E4B-it-mmproj-BF16.gguf')

    def test_windows_wide_paths(self):
        handle = MagicMock(api='ailiaSpeech')
        with patch.object(sys, 'platform', 'win32'):
            Handle.call(handle, 'OpenVadFileA', '音声.onnx'.encode(), 0)
        handle.lib.ailiaSpeechOpenVadFileW.assert_called_once_with(handle.ptr, '音声.onnx', 0)

    def test_microphone_and_persistent_output(self):
        sd = MagicMock()
        samples = np.zeros((800, 1), dtype='f')
        sd.InputStream.return_value.__enter__.return_value.read.return_value = samples, False
        with patch.dict(sys.modules, sounddevice=sd), patch.object(sys, 'platform', 'darwin'):
            frames = microphone('1', lambda: None)
            self.assertEqual(next(frames).shape, (800,))
            frames.close()
            sd.InputStream.assert_called_once_with(device=1, samplerate=16000, channels=1, dtype='float32')
            player = Playback(False)
            out = sd.OutputStream.return_value
            out.active = False
            for _ in range(2):
                player.play((samples[:, 0], 16000), lambda: None, lambda _: None)
                player.drain()
            player.close()
            sd.OutputStream.assert_called_once()
            self.assertEqual(out.start.call_count, 2)
            self.assertEqual(out.stop.call_count, 2)
            out.close.assert_called_once()
