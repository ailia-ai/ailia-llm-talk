"""Small Python binding to the ailia C SDK. Each handle belongs to its worker."""
import ctypes as C
import json
import os
import sys
import re
import wave
from pathlib import Path

import numpy as np

from .models import VOICE, gemma_files, whisper_files

ROOT = Path(__file__).resolve().parent.parent
SDK = Path(os.environ.get('AILIA_SDK', ROOT / 'sdk')).resolve()
EXT = {'win32': '.dll', 'darwin': '.dylib'}.get(sys.platform, '.so')
if sys.platform == 'win32' and SDK.is_dir():
    _dll_dir = os.add_dll_directory(str(SDK))


def library(kind):
    name = ('ailia_' if sys.platform == 'win32' else 'libailia_') + kind.lower() + EXT
    path = SDK / name
    return C.CDLL(str(path) if path.exists() else name)


U = C.c_uint
P = C.c_void_p
CALLBACK = C.CFUNCTYPE(C.c_int, P, C.c_char_p)


def encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':')).encode()


class NativeError(RuntimeError):
    def __init__(self, name, status, detail):
        self.status = status
        super().__init__(f'{name} ({status}) {detail}')


class Handle:
    def __init__(self, kind):
        self.kind = kind
        self.ptr = P()
        self.lib = library(kind)
        if kind != 'LLM':
            self.bridge = C.CDLL(str(ROOT / 'agent' / ('bridge' + EXT)))
        self.api = 'ailia' + kind
        if kind == 'LLM':
            self.check('ailiaLLMCreate', self.lib.ailiaLLMCreate(C.byref(self.ptr)))
        else:
            create = 'create_' + kind.lower()
            self.check(create, getattr(self.bridge, create)(C.byref(self.ptr)))

    def check(self, name, status):
        if status:
            detail = getattr(self.lib, self.api + 'GetErrorDetail')
            detail.restype = C.c_char_p
            message = detail(self.ptr) if self.ptr else None
            raise NativeError(name, status, (message or b'').decode(errors='replace'))

    def call(self, method, *args):
        if sys.platform == 'win32' and method.endswith('FileA'):
            method = method[:-1] + 'W'
            args = tuple(os.fsdecode(a) if isinstance(a, bytes) else a for a in args)
        name = self.api + method
        self.check(name, getattr(self.lib, name)(self.ptr, *args))

    def number(self, method, *args):
        result = U()
        self.call(method, C.byref(result), *args)
        return result.value

    def string(self, method, size_method=None):
        n = self.number(size_method or method + 'Size')
        if not n:
            return b''
        buf = C.create_string_buffer(n)
        self.call(method, buf, n)
        return buf.value

    def close(self):
        if self.ptr:
            destroy = getattr(self.lib, self.api + 'Destroy')
            destroy.restype = None
            destroy(self.ptr)
            self.ptr = P()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()


def package(cfg, product, suffix=''):
    backend = getattr(cfg, product)
    if backend == 'cpu':
        # Speech and Voice use separate ONNX files instead of a single package.
        if product != 'llm':
            raise ValueError(f'{product} uses ONNX files on CPU')
        return Path(cfg.models) / gemma_files(cfg.gemma)[suffix]
    soc = cfg.qnn_soc if backend == 'qnn' else cfg.neuron_soc
    if product == 'voice':
        stem = f'gpt_sovits_v2_pro_{soc}_int16'
    elif product == 'speech':
        stem = f'whisper-{cfg.whisper}-{soc}-int16'
    else:
        stem = f'gemma4-{cfg.gemma}-{soc}-int16-{suffix}'
    path = Path(cfg.models) / f'{stem}.{backend}'
    if backend == 'qnn' and product == 'llm' and not path.exists():
        local = path.with_name(stem + '-v1.6.0.qnn')
        if local.exists():
            return local
    return path


def model_path(path):
    if not path.is_file():
        raise FileNotFoundError(f'モデルがありません: {path}')
    return bytes(path.resolve())


def switching(net, cfg, product):
    if getattr(cfg, product) == 'qnn' and cfg.switching:
        net.call('SetQNNGraphSwitching', 1)


class Speech(Handle):
    def __init__(self):
        super().__init__('Speech')

    def open(self, cfg, partial):
        switching(self, cfg, 'speech')
        if cfg.speech == 'cpu':
            encoder, decoder = (model_path(Path(cfg.models) / f) for f in whisper_files(cfg.whisper)[:2])
        else:
            encoder = decoder = model_path(package(cfg, 'speech'))
        typ = {'tiny': 0, 'base': 1, 'small': 2, 'medium': 3, 'large-v3': 5, 'large-v3-turbo': 5}[cfg.whisper]
        self.call('OpenModelFileA', encoder, decoder, typ)
        self.call('OpenVadFileA', model_path(Path(cfg.assets) / 'silero_vad_v6_2.onnx'), 0)
        self.call('SetSilentThreshold', C.c_float(.5), C.c_float(.25), C.c_float(1))
        if cfg.language != 'auto':
            self.call('SetLanguage', cfg.language.encode())
        self.callback = CALLBACK(lambda _, text: partial((text or b'').decode(errors='replace')))
        self.call('SetIntermediateCallback', self.callback, None)

    def push(self, samples, rate):
        x = np.ascontiguousarray(samples, dtype=np.float32)
        self.call('PushInputData', P(x.ctypes.data), 1, x.size, rate)

    def finish(self, check):
        self.call('FinalizeInputData')
        parts = []
        while self.number('VadBuffered'):
            check()
            self.call('Transcribe')
            for i in range(self.number('GetTextCount')):
                text = C.c_char_p()
                self.check('GetText', self.bridge.speech_text(self.ptr, i, C.byref(text)))
                parts.append((text.value or b'').decode())
        if not self.number('Complete'):
            raise RuntimeError('Whisperの入力が未処理です')
        return ''.join(parts).strip()


class Gemma(Handle):
    def __init__(self):
        super().__init__('LLM')

    def select_cpu(self):
        count = U()
        self.check('GetBackendCount', self.lib.ailiaLLMGetBackendCount(C.byref(count)))
        for index in range(count.value):
            name = C.c_char_p()
            self.check('GetBackendName', self.lib.ailiaLLMGetBackendName(C.byref(name), index))
            if name.value == b'CPU':
                self.call('SetBackend', index)
                return
        raise RuntimeError('ailia LLM CPU backend unavailable')

    def open(self, cfg):
        if cfg.llm == 'cpu':
            self.select_cpu()
        switching(self, cfg, 'llm')
        self.call('OpenModelFileA', model_path(package(cfg, 'llm', 'mtp')), 8192 if cfg.llm == 'cpu' else 0)
        if cfg.mtp:
            self.call('OpenMtpModelFileA', model_path(package(cfg, 'llm', 'mtp-assistant')), 3)
        if cfg.mode in ('voiceagent', 'vlm', 'alm'):
            self.call('OpenMultimodalProjectorFileA', model_path(package(cfg, 'llm', 'mmproj')))
        temperature = .4 if cfg.mode in ('llm', 'vlm', 'alm') else 0
        self.call('SetSamplingParams', 40, C.c_float(.9), C.c_float(temperature), 1234)
        self.context = self.number('GetContextSize')


def reading(text):
    if not re.search('[ぁ-ヿ㐀-鿿ㇰ-ㇿＡ-Ｚａ-ｚｦ-ﾟ]', text) and re.search('[A-Za-z]', text):
        return text, 1
    text = re.sub('DeepMind', 'ディープマインド', text, flags=re.I)
    text = re.sub('Google', 'グーグル', text, flags=re.I)
    return re.sub('(?<=[ァ-ヿ]) +(?=[ァ-ヿ])', '', text), 2


class Voice(Handle):
    def __init__(self):
        super().__init__('Voice')

    def phones(self, text):
        value, lang = reading(text)
        self.call('GraphemeToPhoneme', value.encode(), lang)
        return self.string('GetFeatures', 'GetFeatureLength')

    def open(self, cfg):
        host = Path(cfg.assets) / 'host'
        encoder = model_path(host / 't2s_encoder.onnx')
        dictionary = bytes((Path(cfg.assets) / 'dict').resolve())
        user_dict = Path(cfg.assets) / 'user.dict'

        def japanese(net):
            if user_dict.is_file():
                net.call('SetUserDictionaryFileA', bytes(user_dict.resolve()), 0)
            net.call('OpenDictionaryFileA', dictionary, 0)

        def reference(ref):
            japanese(ref)
            with wave.open(str(ROOT / 'reference_audio_captured_by_ax.wav')) as f:
                x = np.frombuffer(f.readframes(f.getnframes()), '<i2').astype('f') / 32768
                ref.call('SetReference', P(x.ctypes.data), x.nbytes, 1, f.getframerate(),
                         ref.phones('水をマレーシアから買わなくてはならない。'))

        ssl, sv = (model_path(host / f) for f in ('cnhubert.onnx', 'sv.onnx'))
        if cfg.voice == 'cpu':
            first, next_step, vits = (model_path(Path(cfg.models) / f) for f in VOICE)
            self.call('OpenGPTSoVITSV2ProModelFileA', encoder, first, next_step, ssl, vits, sv, None, None)
            reference(self)
        else:
            bundle = model_path(package(cfg, 'voice'))
            with Voice() as ref:
                switching(ref, cfg, 'voice')
                ref.call('OpenGPTSoVITSV2ProModelFileA', encoder, None, None, ssl, bundle, sv, None, None)
                reference(ref)
                data = C.create_string_buffer(ref.number('GetReferenceDataSize'))
                ref.call('GetReferenceData', data, len(data))
            switching(self, cfg, 'voice')
            self.call('OpenGPTSoVITSV2ProModelFileA', encoder, bundle, None, None, None, None, None, None)
            japanese(self)
            self.call('SetReferenceData', data, len(data))
        english = Path(cfg.assets) / 'g2p_en'
        if english.is_dir():
            self.call('OpenDictionaryFileA', bytes(english.resolve()), 1)

    def synthesize_query(self, text):
        # Stabilize only the generated test stimulus. Replies retain SDK defaults.
        self.call('SetSamplingParameters', C.c_float(1), 1, C.c_float(1), C.c_float(1.35))
        try:
            return self.synthesize(text)
        finally:
            self.call('SetSamplingParameters', C.c_float(-1), -1, C.c_float(-1), C.c_float(-1))

    def synthesize(self, text):
        self.call('Inference', self.phones(text))
        n, ch, rate = U(), U(), U()
        self.call('GetWaveInfo', C.byref(n), C.byref(ch), C.byref(rate))
        if not n.value or ch.value != 1:
            raise RuntimeError('音声合成結果が空かモノラルではありません')
        x = np.empty(n.value, dtype='f')
        self.call('GetWave', P(x.ctypes.data), x.nbytes)
        return x, rate.value
