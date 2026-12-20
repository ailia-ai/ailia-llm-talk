"""Shared model names for setup and inference."""
from pathlib import Path
import re
import sys

BACKENDS = ('cpu', 'neuron', 'qnn')
VOICE = ('t2s_fsdec.onnx', 't2s_sdec.opt.onnx', 'vits.onnx')


def default_backend():
    if sys.platform == 'linux' and any(Path('/usr/lib').glob('libneuron*adapter*.so*')):
        return 'neuron'
    return 'cpu'


def whisper_files(size):
    stem, ext = {'large-v3': ('large_v3', ''), 'large-v3-turbo': ('turbo', '.opt')}.get(size, (size, '.opt3'))
    files = [f'encoder_{stem}{ext}.onnx', f'decoder_{stem}_fix_kv_cache{ext}.onnx']
    if stem == 'large_v3':
        files.extend(['encoder_large_v3_weights.pb', 'decoder_large_v3_fix_kv_cache_weights.pb'])
    elif stem == 'turbo':
        files.append('encoder_turbo_weights.opt.pb')
    return files


def gemma_files(size):
    name = 'gemma-4-' + size.upper()
    return {'mtp': name + '-it-qat-Q4_0.gguf',
            'mtp-assistant': 'mtp-' + name + '-it-Q4_0.gguf',
            'mmproj': name + '-it-mmproj-BF16.gguf'}


def package(cfg, product, suffix=''):
    backend = getattr(cfg, product)
    if backend == 'cpu':
        # Speech and Voice use separate ONNX files instead of a single package.
        if product != 'llm':
            raise ValueError(f'{product} uses ONNX files on CPU')
        return Path(cfg.models) / gemma_files(cfg.gemma)[suffix]
    soc = cfg.qnn_soc if backend == 'qnn' else cfg.neuron_soc
    if not re.fullmatch(r'[a-zA-Z0-9_-]+', soc):
        raise ValueError(f'Invalid SoC: {soc}')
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
