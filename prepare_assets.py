"""Download sample media, voice assets and CPU or NPU models."""
import argparse
from pathlib import Path

from agent.download import BASE, auxiliary, fetch, prepare_npu, products
from agent.models import BACKENDS, VOICE, gemma_files, whisper_files


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--assets', default='assets', type=Path)
    p.add_argument('--models', default='models', type=Path)
    p.add_argument('--gemma', choices=['e2b', 'e4b'], default='e2b')
    p.add_argument('--whisper', choices=['tiny', 'base', 'small', 'medium', 'large-v3', 'large-v3-turbo'], default='medium')
    group = p.add_mutually_exclusive_group()
    group.add_argument('--backend', choices=BACKENDS)
    for backend in BACKENDS:
        group.add_argument('--' + backend, dest='backend', action='store_const', const=backend)
    p.add_argument('--neuron-soc', default='mt8391')
    p.add_argument('--qnn-soc', default='sm7635')
    p.add_argument('--mtp', action=argparse.BooleanOptionalAction)
    p.add_argument('--mode', choices=['all', 'voiceagent', 'speech2text', 'llm', 'vlm', 'alm', 'tooluse'], default='all')
    group.add_argument('--samples-only', action='store_true', help='Fetch only the VLM/ALM and Speech2Text examples')
    args = p.parse_args()

    selected = set(products(args.mode, True))
    if args.backend in ('neuron', 'qnn'):
        args.speech = args.llm = args.voice = args.backend
        args.speak = True
        args.query = args.input = args.camera = args.mic = None
        if args.mtp is None:
            args.mtp = args.gemma == 'e2b'
        prepare_npu(args)
        if args.mode == 'speech2text':
            auxiliary(args.assets, (), ['demo.wav'])
    else:
        auxiliary(args.assets, () if args.samples_only else selected, ['person.jpg', 'demo.wav'])
        if args.backend == 'cpu':
            files = gemma_files(args.gemma)
            if args.mtp is False:
                del files['mtp-assistant']
            if args.mode not in ('voiceagent', 'vlm', 'alm', 'all'):
                del files['mmproj']
            for product, folder, names in [('speech', 'whisper', whisper_files(args.whisper)),
                                           ('llm', 'gemma', files.values()),
                                           ('voice', 'gpt-sovits-v2-pro', VOICE)]:
                if product in selected:
                    for name in names:
                        fetch(BASE + folder + '/' + name, args.models / name)
