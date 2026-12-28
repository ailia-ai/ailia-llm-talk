"""Per-worker models backed by the ailia Python packages."""
from contextlib import closing
import ctypes as C
from pathlib import Path
import re
import wave

import ailia_llm
import ailia_speech
from ailia_voice import GPTSoVITSV2Pro
import numpy as np

from .models import needs_projector, package, voice_files, whisper_files

ROOT = Path(__file__).resolve().parent.parent


def switching(net, cfg, product):
    if getattr(cfg, product) == 'qnn' and cfg.switching:
        net.set_qnn_graph_switching(True)


class Speech:
    def __init__(self, *, live=False):
        self.live = live

    def __enter__(self):
        flags = ailia_speech.AILIA_SPEECH_FLAG_LIVE if self.live else ailia_speech.AILIA_SPEECH_FLAG_NONE
        self.model = ailia_speech.AiliaSpeechModel(num_thread=4, flags=flags)
        return self

    def __exit__(self, *_):
        self.model = None

    def open(self, cfg, partial):
        switching(self.model, cfg, 'speech')
        if cfg.speech == 'cpu':
            encoder, decoder = (Path(cfg.models) / f for f in whisper_files(cfg.whisper)[:2])
        else:
            encoder, decoder = package(cfg, 'speech'), None
        typ = {'tiny': 0, 'base': 1, 'small': 2, 'medium': 3, 'large-v3': 5, 'large-v3-turbo': 5}[cfg.whisper]
        self.model.open(encoder, decoder, typ, vad_path=Path(cfg.assets) / 'silero_vad_v6_2.onnx')
        self.model.set_silent_threshold(.5, 1 if self.live else .25, 1)
        if cfg.language != 'auto':
            self.call('SetLanguage', cfg.language.encode())
        self.callback = ailia_speech.AILIA_SPEECH_USER_API_INTERMEDIATE_CALLBACK(
            lambda _, text: partial((text or b'').decode(errors='replace')))
        self.call('SetIntermediateCallback', self.callback, 0)

    # The microphone loop needs to poll VAD before starting transcription.
    def call(self, method, *args):
        fn = getattr(ailia_speech.dll, 'ailiaSpeech' + method)
        self.model._check(fn(self.model._instance, *args))

    def number(self, method):
        result = C.c_uint()
        self.call(method, C.byref(result))
        return result.value

    def push(self, samples, rate):
        x = np.ascontiguousarray(samples, dtype=np.float32)
        self.call('PushInputData', x, 1, x.size, rate)

    def transcribe(self, check):
        check()
        self.call('Transcribe')
        for i in range(self.number('GetTextCount')):
            text = ailia_speech.AILIASpeechText()
            self.call('GetText', C.byref(text), ailia_speech.AILIA_SPEECH_TEXT_VERSION, i)
            yield text

    def live_lines(self, check, *, final=False):
        def stamp(seconds):
            minutes, seconds = divmod(int(seconds), 60)
            return f'{minutes:02d}:{seconds:02d}'

        if final:
            self.call('FinalizeInputData')
        flag = 'Complete' if final else 'Buffered'
        while bool(self.number(flag)) != final:
            for text in self.transcribe(check):
                line = (text.text or b'').decode().strip()
                if line:
                    yield f'[{stamp(text.time_stamp_begin)} - {stamp(text.time_stamp_end)}] {line}'
        if final:
            self.call('ResetTranscribeState')

    def finish(self, check):
        self.call('FinalizeInputData')
        parts = []
        while self.number('VadBuffered'):
            for text in self.transcribe(check):
                parts.append((text.text or b'').decode())
        if not self.number('Complete'):
            raise RuntimeError('Whisperの入力が未処理です')
        return ''.join(parts).strip()


class Gemma(ailia_llm.AiliaLLM):
    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def load(self, cfg):
        if cfg.llm == 'cpu':
            for backend in self.get_backend_list():
                if backend['backend_name'] == 'CPU':
                    self.set_backend(backend['idx'])
                    break
            else:
                raise RuntimeError('ailia LLM CPU backend unavailable')
        switching(self, cfg, 'llm')
        self.open(str(package(cfg, 'llm', 'mtp')), 8192 if cfg.llm == 'cpu' else 0)
        if cfg.mtp:
            self.open_mtp_model(str(package(cfg, 'llm', 'mtp-assistant')), 3)
        if needs_projector(cfg):
            self.open_multimodal_projector(str(package(cfg, 'llm', 'mmproj')))
        self.temperature = .4 if cfg.mode in ('llm', 'vlm', 'alm') else 0
        if cfg.mode == 'voiceagent' and cfg.voice_mode == 'talk':
            self.temperature = None
        size = C.c_uint()
        self._check(ailia_llm.dll.ailiaLLMGetContextSize(self._instance, C.byref(size)))
        self.context = size.value

    def stream(self, messages):
        if self.temperature is None:
            return self.generate_json(messages)
        return self.generate_json(messages, temp=self.temperature)


def reading(text):
    if not re.search('[ぁ-ヿ㐀-鿿ㇰ-ㇿＡ-Ｚａ-ｚｦ-ﾟ]', text) and re.search('[A-Za-z]', text):
        return text, 1
    text = re.sub('DeepMind', 'ディープマインド', text, flags=re.I)
    text = re.sub('Google', 'グーグル', text, flags=re.I)
    return re.sub('(?<=[ァ-ヿ]) +(?=[ァ-ヿ])', '', text), 2


class Voice(GPTSoVITSV2Pro):
    def __init__(self):
        super().__init__(env_id=0, num_thread=2)

    def load(self, cfg):
        assets = Path(cfg.assets)
        encoder, ssl, sv = (assets / 'host' / f for f in ('t2s_encoder.onnx', 'cnhubert.onnx', 'sv.onnx'))

        def japanese(net):
            user_dict = assets / 'user.dict'
            if user_dict.is_file():
                net._set_user_dictionary(str(user_dict))
            net.open_dictionary(assets / 'dict', 0)

        def reference(ref):
            japanese(ref)
            with wave.open(str(ROOT / 'reference_audio_captured_by_ax.wav')) as f:
                x = np.frombuffer(f.readframes(f.getnframes()), '<i2').astype('f') / 32768
                ref.set_reference_audio('水をマレーシアから買わなくてはならない。', 2, x, f.getframerate())

        if cfg.voice == 'cpu':
            first, next_step, vits = voice_files(cfg)
            self.open(encoder, first, next_step, ssl, vits, sv)
            reference(self)
        else:
            bundle = package(cfg, 'voice')
            with closing(Voice()) as ref:
                switching(ref, cfg, 'voice')
                ref.open(encoder, None, None, ssl, bundle, sv)
                reference(ref)
                data = ref.get_reference_data()
            switching(self, cfg, 'voice')
            self.open(encoder, bundle, None, None, None, None)
            japanese(self)
            self.set_reference_data(data)
        english = assets / 'g2p_en'
        if english.is_dir():
            self.open_dictionary(english, 1)

    def synthesize_query(self, text):
        self.set_sampling_parameters(1, 1, 1, 1.35)
        try:
            return self.synthesize(text)
        finally:
            self.set_sampling_parameters()

    def synthesize(self, text):
        x, rate = self.synthesize_voice(*reading(text))
        if x is None or not x.size:
            raise RuntimeError('音声合成結果が空です')
        return x, rate
