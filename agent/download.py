"""Download sample media, voice assets and CPU or NPU models."""
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

from .models import VOICE_DIR, package, voice_files, whisper_files

BASE = 'https://storage.googleapis.com/ailia-models/'
GROUPS = [
    ('silero-vad', '', 'silero_vad_v6_2.onnx'),
    (VOICE_DIR, 'host', 't2s_encoder.onnx cnhubert.onnx sv.onnx'),
    ('gpt-sovits-v3', '', 'user.dict'),
    ('open_jtalk/open_jtalk_dic_utf_8-1.11', 'dict',
     'char.bin COPYING left-id.def matrix.bin pos-id.def rewrite.def right-id.def sys.dic unk.dic'),
    ('g2p_en', 'g2p_en', 'averaged_perceptron_tagger_classes.txt averaged_perceptron_tagger_tagdict.txt '
     'averaged_perceptron_tagger_weights.txt cmudict g2p_decoder.onnx g2p_encoder.onnx homographs.en')
]

SAMPLES = ('https://raw.githubusercontent.com/ailia-ai/ailia-models-kotlin/'
           'c38be5fcccb4bae8e42d6da4376976e20cf158c8/app/src/main/res/raw/')

MODEL_PATHS = {
    'cpu': {'speech': 'whisper', 'llm': 'gemma', 'voice': VOICE_DIR},
    'neuron': {'speech': 'whisper/neuron_adapter/v1.7.0', 'llm': 'gemma/neuron_adapter/v1.6.0',
               'voice': 'gpt-sovits-v2-pro/neuron_adapter/v1.7.0'},
    'qnn': {'speech': 'whisper/qnn/v1.6.0', 'llm': 'gemma/qnn/v1.6.0',
            'voice': 'gpt-sovits-v2-pro/qnn/v1.7.0'},
}


def fetch(url, path, progress=print, check=lambda: None):
    if path.is_file() and path.stat().st_size:
        return
    check()
    path.parent.mkdir(exist_ok=True, parents=True)
    progress(f'↓ {path.name}')
    with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
        part = Path(tmp) / path.name
        try:
            with urllib.request.urlopen(url, timeout=90) as src, part.open('wb') as dst:
                size = int(src.headers.get('Content-Length', 0))
                last = 0
                while chunk := src.read(1024 * 1024):
                    check()
                    dst.write(chunk)
                    if size >= 16 * 1024 * 1024:
                        percent = dst.tell() * 100 // size
                        if last + 5 <= percent < 100:
                            progress(f'↓ {path.name}  {percent}%')
                            last = percent
        except urllib.error.URLError as exc:
            raise OSError(f'{url}: {exc}') from exc
        if not part.stat().st_size or (size and part.stat().st_size != size):
            raise IOError(f'Incomplete download: {url}')
        check()
        part.replace(path)
        if size >= 16 * 1024 * 1024:
            progress(f'↓ {path.name}  100%')


def products(mode, voice):
    if mode in ('voiceagent', 'speech2text'):
        yield 'speech'
    if mode != 'speech2text':
        yield 'llm'
    if mode == 'voiceagent' and voice:
        yield 'voice'


def auxiliary(assets, selected, samples, progress=print, check=lambda: None):
    for filename in samples:
        fetch(SAMPLES + filename, assets / filename, progress, check)
    for folder, local, names in GROUPS:
        product = 'speech' if folder == 'silero-vad' else 'voice'
        if product in selected:
            for name in names.split():
                fetch(BASE + folder + '/' + name, assets / local / name, progress, check)


def prepare_models(cfg, progress=print, check=lambda: None):
    selected = list(products(cfg.mode, cfg.speak or cfg.query))
    samples = []
    if cfg.mode == 'vlm' and not (cfg.input or cfg.camera):
        samples = ['person.jpg']
    elif cfg.mode == 'alm' and not (cfg.input or cfg.mic):
        samples = ['demo.wav']
    elif cfg.mode == 'speech2text' and cfg.input and Path(cfg.input) == Path(cfg.assets) / 'demo.wav':
        samples = ['demo.wav']
    auxiliary(Path(cfg.assets), selected, samples, progress, check)
    for product in selected:
        backend = getattr(cfg, product)
        folder = BASE + MODEL_PATHS[backend][product] + '/'
        if backend == 'cpu' and product != 'llm':
            paths = (voice_files(cfg) if product == 'voice' else
                     [Path(cfg.models) / name for name in whisper_files(cfg.whisper)])
            for path in paths:
                fetch(folder + path.name, path, progress, check)
            continue
        suffixes = ['']
        if product == 'llm':
            suffixes = ['mtp']
            if cfg.mtp:
                suffixes.append('mtp-assistant')
            if cfg.mode in ('voiceagent', 'vlm', 'alm'):
                suffixes.append('mmproj')
        for suffix in suffixes:
            path = package(cfg, product, suffix)
            remote = path.name.replace('-v1.6.0.qnn', '.qnn')
            fetch(folder + remote, path, progress, check)
