"""Gemma Voice Agent conversation and tool calls."""
import base64
import json
import math
import re
import subprocess
from pathlib import Path


TALK_PROMPT = ("You are a friendly conversation partner. Answer in the user’s language unless asked otherwise. "
               "Use natural spoken language. By default, give a direct answer with helpful details in four to eight "
               "short sentences. Follow the user's requested length instead when specified. "
               "For a one-word answer, say only that word and stop. "
               "Avoid markdown, lists, parentheses, emoji and URLs.")
PROMPT = ("You are a helpful voice assistant. Use tools to perform requested actions. "
          "Always answer by calling functions: call speak to talk to the user, after any other function results.")
CONTINUE = (" Continue exactly from the last assistant message. Complete its unfinished final sentence or line "
            "before moving on. Do not repeat, summarize, or restart the answer.")
TOOLS = Path(__file__).with_name('tools.json').read_text(encoding='utf-8')
MARKERS = ('<|tool_call>', '<tool_call|>', '<|tool_response>', '<tool_response|>',
           '<|channel>', '<channel|>', '<|turn>', '<turn|>', '<eos>', '<think>')
QUOTE = '<|"|>'
SPEAK = '<|tool_call>call:speak{text:' + QUOTE


class Cancelled(Exception):
    pass


def preview(raw, *, allow_speak=True):
    """Never expose a partial control token, even across MTP batches."""
    def safe(text):
        i = text.rfind('<')
        if i >= 0 and any(m.startswith(text[i:]) for m in (*MARKERS, QUOTE)):
            return text[:i]
        return text

    end = min((raw.index(m) for m in MARKERS if m in raw), default=len(raw))
    value = safe(raw[:end])
    if not allow_speak:
        return value.lstrip()
    for part in raw.split(SPEAK)[1:]:
        value += safe(part.partition(QUOTE)[0])
    return value.lstrip()


class Phrases:
    def __init__(self, submit):
        self.submit = submit
        self.used = 0

    def update(self, text, final=False):
        pending = text[self.used:]
        # Wait for the next character before treating a decimal point as punctuation.
        start = 0
        boundary = False
        for i, c in enumerate(pending):
            numeric = c in '.,，．' and i and pending[i - 1].isdigit()
            if numeric and i + 1 == len(pending) and not final:
                break
            decimal = numeric and i + 1 < len(pending) and pending[i + 1].isdigit()
            punct = c in '。、！？!?.,，．' and not decimal
            if c in '\r\n' or (boundary and not punct and not c.isspace() and c not in "」』）)]】〉》”’\"'"):
                self.flush(pending[start:i])
                start = i + int(c in '\r\n')
                boundary = False
            if punct:
                boundary = True
        if final:
            self.flush(pending[start:])
            self.used = 0
        else:
            self.used += start

    def flush(self, phrase):
        if any(c.isalnum() for c in phrase):
            self.submit(phrase.strip())


def arguments(call):
    args = call['function']['arguments']
    return json.loads(args) if isinstance(args, str) else args


def result(call, data):
    return dict(role='tool', tool_call_id=call['id'], content=json.dumps(data, ensure_ascii=False, separators=(',', ':')))


class Dialogue:
    def __init__(self, model, emit, photo, *, mode='talk'):
        self.agent = mode == 'agent'
        self.model = model
        self.emit = emit
        self.photo = photo
        self.history = []
        self.temperature = None

    def tool(self, call, photos):
        name = call['function']['name']
        args = arguments(call)
        if name == 'speak':
            return {'status': 'spoken'}
        if name == 'set_air_conditioner_temperature':
            t = float(args['temperature'])
            if not math.isfinite(t):
                raise ValueError('設定温度は有限の数値で指定してください')
            self.temperature = t
            self.emit('temperature', t)
            return {'status': 'ok', 'temperature': t}
        if name == 'take_photo':
            image = self.photo()
            photos.append(dict(type='image', data=base64.b64encode(image).decode()))
            self.emit('photo', image)
            return {'status': 'ok', 'message': '写真を撮影しました。'}
        return {'error': 'unknown tool: ' + name}

    def answer(self, text, check, phrases):
        model = self.model
        tools = json.loads(TOOLS) if self.agent else None
        if self.agent and self.temperature is not None:
            tools[0]['function']['description'] = f'エアコンの設定温度を変更します。現在は{self.temperature}度です。'
        model.set_tools(tools)
        model.set_thinking(False)
        turn = [dict(role='user', content=text)]
        prior = self.history[-3:]
        continued = partial = ''
        rounds = empty = 0
        try:
            while True:
                check()
                system = (PROMPT if self.agent else TALK_PROMPT) + (CONTINUE if continued else '')
                messages = [dict(role='system', content=system)] + sum(prior, []) + turn
                raw = partial = ''
                complete = False
                space = None
                for delta in model.stream(messages):
                    check()
                    if space is None:
                        space = model.context - model.prompt_token_count() - 16
                        if space < 64 or (space < 256 and prior):
                            break
                    raw += delta
                    visible = preview(raw, allow_speak=self.agent)
                    check()
                    if visible != partial:
                        partial = visible
                        self.emit('answer', continued + partial)
                        phrases.update(continued + partial)
                    used = model.generated_token_count()
                    if used + 4 >= space or (used >= space - max(32, space // 8)
                                            and re.search(r'[。！？!?\n]\s*$', partial)):
                        break
                else:
                    complete = not model.context_full()
                if not complete:
                    if prior and not partial:
                        prior = prior[1:]
                        continue
                    empty = 0 if partial else empty + 1
                    if empty > 3:
                        raise RuntimeError('対話がコンテキストに収まりません')
                    continued += partial
                    prior = []
                    # Keep the request and a bounded continuation, never orphan a tool result.
                    turn = turn[:1] + [dict(role='assistant', content=continued[-model.context // 8:]),
                                       dict(role='user', content='続けてください')]
                    partial = ''
                    continue
                check()
                response = model.get_response_json()
                calls = response.get('tool_calls') or []
                if calls and not self.agent:
                    raise RuntimeError('Unexpected tool call in Talk mode')
                spoken = ''.join(arguments(c)['text'] for c in calls if c['function']['name'] == 'speak')
                answer = continued + ((response.get('content') or '') + spoken).strip()
                turn.append(response)
                partial = ''
                self.emit('answer', answer)
                phrases.update(answer, True)
                photos = []
                for call in calls:
                    check()
                    try:
                        data = self.tool(call, photos)
                    except (TypeError, ValueError, KeyError, OSError, RuntimeError, subprocess.SubprocessError) as exc:
                        data = {'error': str(exc)}
                    turn.append(result(call, data))
                if all(c['function']['name'] == 'speak' for c in calls):
                    if not answer:
                        raise RuntimeError('応答が空でした')
                    self.history = prior + [turn]
                    return answer
                if photos:
                    turn.append(dict(role='user', content=[
                        dict(type='text', text='撮影した写真です。元の依頼に、この写真を踏まえて答えてください。'), *photos]))
                rounds += 1
                if rounds > 8:
                    raise RuntimeError('ツールの呼び出しが上限に達しました')
                continued = ''
                self.emit('answer', '')
        except Cancelled:
            if partial:
                turn.append(dict(role='assistant', content=partial))
            # Call IDs can repeat between rounds. Match only the final round.
            for i in range(len(turn) - 1, -1, -1):
                if turn[i]['role'] == 'assistant':
                    answered = {m.get('tool_call_id') for m in turn[i+1:]}
                    for call in turn[i].get('tool_calls') or []:
                        if call['id'] not in answered:
                            turn.append(result(call, {'error': 'cancelled'}))
                    break
            if len(turn) > 1:
                self.history = prior + [turn]
            raise
