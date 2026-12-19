"""Standalone Gemma demos. A session owns its history and at most one media input."""
import base64
import json
import math
import time
from pathlib import Path

from .dialogue import arguments, preview, result
from .sdk import encode

MODES = {'voiceagent': 'Voice Agent', 'llm': 'LLM', 'vlm': 'VLM', 'alm': 'ALM',
         'tooluse': 'Tool Use', 'speech2text': 'Speech2Text'}
PROMPTS = {'llm': 'Hello!', 'vlm': 'What is in this image?',
           'alm': '入力された音声の内容を説明してください', 'tooluse': 'エアコンの温度を20度にしてください'}
SAMPLES = {'vlm': 'person.jpg', 'alm': 'demo.wav', 'speech2text': 'demo.wav'}
AC = 'set_air_conditioner_temperature'
TOOLS = [{'type': 'function', 'function': {
    'name': AC, 'description': 'エアコンの設定温度を変更します。',
    'parameters': {'type': 'object', 'properties': {
        'temperature': {'type': 'number', 'description': '設定温度(摂氏)'}},
        'required': ['temperature']}}}]


def media_path(cfg):
    return Path(cfg.input) if cfg.input else Path(cfg.assets) / SAMPLES[cfg.mode]


class Chat:
    def __init__(self, model, mode, emit, media=None):
        self.model, self.mode, self.emit = model, mode, emit
        self.media = media
        self.history = []
        if mode == 'llm':
            self.history.append(dict(role='system', content='You are a helpful assistant. Keep your responses brief and concise.'))
        model.call('SetTools', encode(TOOLS) if mode == 'tooluse' else None)
        model.call('SetThinking', 0)

    def user(self, text):
        if self.history or self.media is None:
            return dict(role='user', content=text)
        prompt = dict(type='text', text=text)
        attachment = dict(type='image' if self.mode == 'vlm' else 'audio',
                          data=base64.b64encode(self.media).decode())
        return dict(role='user', content=[attachment, prompt] if self.mode == 'vlm' else [prompt, attachment])

    def execute(self, call):
        if call['function']['name'] != AC:
            return {'error': 'unknown tool'}
        try:
            value = float(arguments(call)['temperature'])
            if not math.isfinite(value):
                raise ValueError
        except (KeyError, TypeError, ValueError, OverflowError):
            return {'error': 'invalid temperature'}
        self.emit('temperature', value)
        return {'status': 'ok', 'temperature': value}

    def answer(self, text, check):
        # Commit only a completed exchange, including tool results in call order.
        start = time.monotonic()
        turn = [self.user(text)]
        for _ in range(8):
            check()
            self.model.call('SetPromptJson', encode(self.history + turn))
            raw = ''
            while True:
                check()
                if self.model.number('Generate'):
                    break
                raw += self.model.string('GetDeltaText').decode(errors='replace')
                if start is not None and raw:
                    self.emit('ttft', time.monotonic() - start)
                    start = None
                self.emit('answer', preview(raw))
            check()
            response = json.loads(self.model.string('GetResponseJson'))
            turn.append(response)
            calls = response.get('tool_calls') or []
            if not calls:
                answer = (response.get('content') or '').strip()
                if not answer:
                    raise RuntimeError('応答が空でした')
                self.history.extend(turn)
                self.emit('answer', answer)
                return
            if self.mode != 'tooluse':
                raise RuntimeError('Unexpected tool call')
            for call in calls:
                check()
                data = self.execute(call)
                self.emit('tool', call['function']['name'] + ' → ' + encode(data).decode())
                turn.append(result(call, data))
        raise RuntimeError('ツールの呼び出しが上限に達しました')
