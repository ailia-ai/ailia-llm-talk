"""Shared model names for setup and inference."""
from pathlib import Path
import re
from ailia_llm import AiliaLLM
from ailia_speech import AiliaSpeechModel
from ailia_voice import GPTSoVITSV2Pro

BACKENDS = ('cpu', 'neuron', 'qnn')
VOICE_DIR = 'gpt-sovits-v2-pro'


def needs_projector(cfg):
    return cfg.mode in ('vlm', 'alm') or (cfg.mode == 'voiceagent' and cfg.voice_mode == 'agent')


def voice_files(cfg):
    # Older GPT-SoVITS models use the same filenames with incompatible inputs.
    root = Path(cfg.models) / VOICE_DIR
    return [root / name for name in ('t2s_fsdec.onnx', 't2s_sdec.opt.onnx', 'vits.onnx')]


def configure_backends(cfg):
    cfg.socs = {}
    for product, api in [('speech', AiliaSpeechModel), ('llm', AiliaLLM), ('voice', GPTSoVITSV2Pro)]:
        requested = getattr(cfg, product) or cfg.backend
        detected = 'cpu'
        if requested != 'cpu' or not cfg.headless:
            try:
                soc = (api.get_model_name() or '').lower()
            except RuntimeError:
                soc = ''
            if re.fullmatch(r'mt[0-9]+', soc):
                detected = 'neuron'
            elif re.fullmatch(r'(sm|sc|qcs|qcm|sa)[0-9]+[a-z]*', soc):
                detected = 'qnn'
            if detected != 'cpu':
                cfg.socs[product] = (detected, soc)
        setattr(cfg, product, requested or detected)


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
    if not soc:
        detected, name = cfg.socs.get(product, (None, None))
        if backend != detected:
            raise ValueError(f'{product}: cannot detect a {backend} SoC. Specify --{backend}-soc.')
        soc = name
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
