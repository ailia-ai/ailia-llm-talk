import sys
import unittest
from unittest.mock import MagicMock, patch

import numpy as np

from agent.audio import microphone
from agent.models import package, gemma_files, whisper_files
from agent.playback import Playback
from agent.sdk import Gemma, Speech
from main import parse, raise_fd_limit


class DesktopTests(unittest.TestCase):
    def test_linux_fd_limit(self):
        limit = MagicMock(RLIM_INFINITY=-1)
        with patch.object(sys, 'platform', 'linux'), patch.dict(sys.modules, resource=limit):
            for soft, hard, target in [(1024, 524288, 4096), (512, 2048, 2048), (1024, -1, 4096),
                                       (1024, 1024, None), (4096, 8192, None), (8192, -1, None), (-1, -1, None)]:
                with self.subTest(soft=soft, hard=hard):
                    limit.getrlimit.return_value = soft, hard
                    limit.setrlimit.reset_mock()
                    raise_fd_limit()
                    if target is None:
                        limit.setrlimit.assert_not_called()
                    else:
                        limit.setrlimit.assert_called_once_with(limit.RLIMIT_NOFILE, (target, hard))

    @unittest.skipUnless(sys.platform == 'linux', 'Linux microphone pipe')
    def test_microphone_high_fd(self):
        import fcntl
        import os
        import resource

        soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
        self.addCleanup(resource.setrlimit, resource.RLIMIT_NOFILE, (soft, hard))
        raise_fd_limit()
        if resource.getrlimit(resource.RLIMIT_NOFILE)[0] in range(1025):
            self.skipTest('Hard limit too low for a high descriptor')
        read_fd, write_fd = os.pipe()
        with os.fdopen(read_fd, 'rb') as reader, os.fdopen(write_fd, 'wb') as writer:
            high_fd = fcntl.fcntl(reader, fcntl.F_DUPFD_CLOEXEC, 1024)
            with os.fdopen(high_fd, 'rb', buffering=0) as pipe, patch('agent.audio.subprocess.Popen') as popen:
                popen.return_value.__enter__.return_value.stdout = pipe
                samples = np.array([.25, -.5], dtype='<f4')
                writer.write(samples.tobytes())
                writer.flush()
                frames = microphone('test', lambda: None)
                try:
                    np.testing.assert_array_equal(next(frames), samples)
                finally:
                    frames.close()

    @patch('agent.models.GPTSoVITSV2Pro.get_model_name', return_value='MT6991')
    @patch('agent.models.AiliaLLM.get_model_name', return_value='sm8550')
    @patch('agent.models.AiliaSpeechModel.get_model_name', side_effect=RuntimeError('unavailable'))
    def test_auto_selection(self, speech, llm, voice):
        cfg = parse([])
        self.assertEqual((cfg.mode, cfg.llm, cfg.speech, cfg.voice), ('voiceagent', 'qnn', 'cpu', 'neuron'))
        self.assertEqual(package(cfg, 'voice').name, 'gpt_sovits_v2_pro_mt6991_int16.neuron')
        self.assertEqual(package(cfg, 'llm', 'mtp').name, 'gemma4-e2b-sm8550-int16-mtp.qnn')
        cfg.voice = 'qnn'
        with self.assertRaisesRegex(ValueError, '--qnn-soc'):
            package(cfg, 'voice')
        llm.return_value = 'unknown'
        self.assertEqual(parse([]).llm, 'cpu')
        cfg = parse(['--backend', 'cpu', '--voice', 'neuron', '--neuron-soc', 'mt8391'])
        self.assertEqual(cfg.llm, 'cpu')
        self.assertEqual(package(cfg, 'voice').name, 'gpt_sovits_v2_pro_mt8391_int16.neuron')

    def test_cpu_model_paths(self):
        cfg = parse(['--backend', 'cpu', '--voice-mode', 'agent', '--gemma', 'e4b', '--whisper', 'large-v3-turbo'])
        self.assertTrue(cfg.speak)
        self.assertEqual(whisper_files('large-v3-turbo')[-1], 'encoder_turbo_weights.opt.pb')
        self.assertEqual(len(whisper_files('large-v3')), 4)
        for size in ('e2b', 'e4b'):
            self.assertEqual(gemma_files(size)['mtp'], f'gemma-4-{size.upper()}-it-qat-Q4_0.gguf')
        speech = MagicMock()
        Speech.open(speech, cfg, lambda _: 0)
        encoder, decoder, typ = speech.model.open.call_args.args
        self.assertEqual((encoder.name, decoder.name, typ), ('encoder_turbo.opt.onnx', 'decoder_turbo_fix_kv_cache.opt.onnx', 5))
        llm = MagicMock()
        llm.get_backend_list.return_value = [{'backend_name': 'CPU', 'idx': 1}]
        with patch('agent.sdk.ailia_llm.dll.ailiaLLMGetContextSize'):
            Gemma.load(llm, cfg)
        llm.set_backend.assert_called_once_with(1)
        self.assertTrue(llm.open_multimodal_projector.call_args.args[0].endswith('gemma-4-E4B-it-mmproj-BF16.gguf'))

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
