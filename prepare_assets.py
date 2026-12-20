"""Download sample media, voice assets and optional CPU models."""
import argparse
import shutil
import tempfile
import urllib.request
from pathlib import Path

from agent.models import VOICE, gemma_files, whisper_files

BASE = 'https://storage.googleapis.com/ailia-models/'
GROUPS = [
    ('silero-vad', '', 'silero_vad_v6_2.onnx'),
    ('gpt-sovits-v2-pro', 'host', 't2s_encoder.onnx cnhubert.onnx sv.onnx'),
    ('gpt-sovits-v3', '', 'user.dict'),
    ('open_jtalk/open_jtalk_dic_utf_8-1.11', 'dict',
     'char.bin COPYING left-id.def matrix.bin pos-id.def rewrite.def right-id.def sys.dic unk.dic'),
    ('g2p_en', 'g2p_en', 'averaged_perceptron_tagger_classes.txt averaged_perceptron_tagger_tagdict.txt '
     'averaged_perceptron_tagger_weights.txt cmudict g2p_decoder.onnx g2p_encoder.onnx homographs.en')
]


def fetch(url, path):
    if path.is_file() and path.stat().st_size:
        return
    path.parent.mkdir(exist_ok=True, parents=True)
    print(path, flush=True)
    with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
        part = Path(tmp) / path.name
        with urllib.request.urlopen(url, timeout=90) as src, part.open('wb') as dst:
            shutil.copyfileobj(src, dst)
            expected = src.headers.get('Content-Length')
        if not part.stat().st_size or (expected and int(expected) != part.stat().st_size):
            raise IOError(f'Incomplete download: {url}')
        part.replace(path)


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--assets', default='assets', type=Path)
    p.add_argument('--models', default='models', type=Path)
    p.add_argument('--gemma', choices=['e2b', 'e4b'], default='e2b')
    p.add_argument('--whisper', choices=['tiny', 'base', 'small', 'medium', 'large-v3', 'large-v3-turbo'], default='medium')
    group = p.add_mutually_exclusive_group()
    group.add_argument('--cpu', action='store_true', help='Also fetch ONNX and GGUF models for all six modes')
    group.add_argument('--samples-only', action='store_true', help='Fetch only the VLM/ALM and Speech2Text examples')
    args = p.parse_args()
    root = args.assets
    samples = ('https://raw.githubusercontent.com/ailia-ai/ailia-models-kotlin/'
               'c38be5fcccb4bae8e42d6da4376976e20cf158c8/app/src/main/res/raw/')
    for filename in ('person.jpg', 'demo.wav'):
        fetch(samples + filename, root / filename)
    if args.samples_only:
        raise SystemExit(0)
    for folder, local, names in GROUPS:
        for name in names.split():
            fetch(BASE + folder + '/' + name, root / local / name)

    if args.cpu:
        for folder, names in [('whisper', whisper_files(args.whisper)),
                              ('gemma', gemma_files(args.gemma).values()),
                              ('gpt-sovits-v2-pro', VOICE)]:
            for name in names:
                fetch(BASE + folder + '/' + name, args.models / name)
