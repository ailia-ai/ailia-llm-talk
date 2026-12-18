"""Hardware integration check: python3 -m tests.board --assets assets"""
import re

from agent.session import Session
from main import parse


def run(cfg):
    inputs, replies, stages = [], [], []
    current = {'answer': '', 'input': ''}

    def event(key, value):
        if key in current:
            current[key] = value
        if key != 'state':
            return
        print(value, flush=True)
        if value == '考え中':
            inputs.append(current['input'])
            print(inputs[-1], flush=True)
        if value in ('テスト音声を合成中', 'テスト完了') and current['answer']:
            replies.append(current['answer'])
            print(replies[-1], flush=True)
        stages.append(value)

    cfg.query = ['こんにちは。自己紹介をしてください。', '一足す一はいくつですか。']
    Session(cfg, event).run()
    assert stages[-1] == 'テスト完了' and len(inputs) == len(replies) == 2
    assert stages.count('音声認識中') == 2
    if cfg.speak:
        assert stages.count('発話中') == 2
    assert '自己紹介' in inputs[0]
    assert re.search(r'たす|足す|[+＋]', inputs[1]), inputs[1]
    assert re.search(r'[2２二]', replies[1]), replies[1]


if __name__ == '__main__':
    run(parse())
