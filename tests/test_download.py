import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from agent.download import fetch, prepare_models
from agent.sdk import Voice
from agent.session import Session
from main import parse


class DownloadTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def config(self, *args):
        return parse(['--backend', 'neuron', '--neuron-soc', 'mt8391', '--qnn-soc', 'sm7635',
                      '--models', str(self.root),
                      '--assets', str(self.root / 'assets'), *args])

    def urls(self, *args):
        with patch('agent.download.fetch') as download:
            prepare_models(self.config(*args))
            return [call.args[0].split('ailia-models/')[-1] for call in download.call_args_list
                    if call.args[1].parent == self.root]

    def test_auto_neuron_download(self):
        with patch('agent.models.AiliaLLM.get_model_name', return_value='mt6991'), patch('agent.download.fetch') as fetch:
            prepare_models(parse(['--mode', 'llm', '--no-mtp', '--models', str(self.root)]))
        self.assertTrue(fetch.call_args.args[0].endswith('/gemma/neuron_adapter/v1.6.0/gemma4-e2b-mt6991-int16-mtp.neuron'))

    def test_default_voice_agent(self):
        self.assertEqual(self.urls(), [
            'whisper/neuron_adapter/v1.7.0/whisper-medium-mt8391-int16.neuron',
            'gemma/neuron_adapter/v1.6.0/gemma4-e2b-mt8391-int16-mtp.neuron',
            'gemma/neuron_adapter/v1.6.0/gemma4-e2b-mt8391-int16-mtp-assistant.neuron',
            'gemma/neuron_adapter/v1.6.0/gemma4-e2b-mt8391-int16-mmproj.neuron',
            'gpt-sovits-v2-pro/neuron_adapter/v1.7.0/gpt_sovits_v2_pro_mt8391_int16.neuron'])

    def test_model_selection(self):
        self.assertEqual(self.urls('--mode', 'tooluse', '--gemma', 'e4b', '--neuron-soc', 'mt6991'),
                         ['gemma/neuron_adapter/v1.6.0/gemma4-e4b-mt6991-int16-mtp.neuron',
                          'gemma/neuron_adapter/v1.6.0/gemma4-e4b-mt6991-int16-mtp-assistant.neuron'])
        self.assertEqual(self.urls('--speech', 'cpu', '--llm', 'qnn', '--no-speak', '--no-mtp'),
                         ['whisper/encoder_medium.opt3.onnx', 'whisper/decoder_medium_fix_kv_cache.opt3.onnx',
                          'gemma/qnn/v1.6.0/gemma4-e2b-sm7635-int16-mtp.qnn',
                          'gemma/qnn/v1.6.0/gemma4-e2b-sm7635-int16-mmproj.qnn'])
        self.assertEqual(self.urls('--backend', 'qnn', '--mode', 'speech2text', '--whisper', 'tiny'),
                         ['whisper/qnn/v1.6.0/whisper-tiny-sm7635-int16.qnn'])
        self.assertEqual(self.urls('--backend', 'cpu', '--mode', 'llm', '--no-mtp'),
                         ['gemma/gemma-4-E2B-it-qat-Q4_0.gguf'])

    def test_cpu_voice_ignores_legacy_models(self):
        cfg = self.config('--backend', 'cpu')
        names = ['t2s_fsdec.onnx', 't2s_sdec.opt.onnx', 'vits.onnx']
        for name in names:
            (self.root / name).write_bytes(b'legacy')
        with patch('agent.download.fetch') as download:
            prepare_models(cfg)
        expected = [self.root / 'gpt-sovits-v2-pro' / name for name in names]
        self.assertEqual([(call.args[0].split('ailia-models/')[-1], call.args[1])
                          for call in download.call_args_list if call.args[1].name in names],
                         [(f'gpt-sovits-v2-pro/{path.name}', path) for path in expected])
        voice = Mock()
        Voice.load(voice, cfg)
        _, first, next_step, _, vits, _ = voice.open.call_args.args
        self.assertEqual([first, next_step, vits], expected)

    def test_local_qnn_files_and_offline(self):
        (self.root / 'gemma4-e2b-sm7635-int16-mtp-v1.6.0.qnn').write_bytes(b'cached')
        with patch('agent.download.urllib.request.urlopen') as request:
            prepare_models(self.config('--mode', 'llm', '--llm', 'qnn', '--no-mtp'))
            session = Session(self.config('--mode', 'llm', '--offline'), Mock())
            with patch.object(session, 'standalone'):
                session.run()
            request.assert_not_called()

    def test_partial_download_never_becomes_a_model(self):
        path = self.root / 'model.neuron'
        with patch('agent.download.urllib.request.urlopen') as request:
            for body in (b'bad', b'good'):
                request.return_value = io.BytesIO(body)
                request.return_value.headers = {'Content-Length': '4'}
                if body == b'bad':
                    with self.assertRaises(IOError):
                        fetch('https://example.org/model', path, Mock())
                    self.assertFalse(path.exists())
                else:
                    fetch('https://example.org/model', path, Mock())
                    fetch('https://example.org/model', path, Mock())
            self.assertEqual(request.call_count, 2)
            self.assertEqual(path.read_bytes(), b'good')
