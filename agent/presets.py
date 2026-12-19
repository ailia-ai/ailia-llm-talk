"""Short button labels and the full prompts sent on click, grouped by UI language."""

PRESETS = {
    'llm': (
        ('NPUとは？', 'NPUの役割を一文で説明してください。',
         'What is an NPU?', 'Explain what an NPU does in one short sentence.'),
        ('CPUとGPUの違い', 'CPUとGPUの違いを具体例を一つ挙げて説明してください。',
         'CPU vs. GPU', 'What is the difference between a CPU and a GPU? Give one example.'),
        ('海の俳句', '海を題材に俳句を一句作ってください。',
         'Write a haiku', 'Write a haiku about the sea.'),
        ('日本語訳', '次の英文を日本語に訳してください。Welcome to our AI demo!',
         'Translate to Japanese', 'Translate this into Japanese: Welcome to our AI demo!'),
    ),
    'vlm': (
        ('画像の説明', 'この画像を一文で説明してください。',
         'Describe the image', 'Describe the picture in one short sentence.'),
        ('主な被写体', 'この画像の主な被写体は何ですか？',
         'Main subject', 'What is the main subject of this image?'),
        ('目立つ色', 'この画像で目立つ色は何ですか？',
         'Colors', 'What colors stand out in this image?'),
        ('写真のタイトル', 'この写真に10文字以内のタイトルを付けてください。',
         'Write a caption', 'Write a caption for this photo in five words or fewer.'),
    ),
    'alm': (
        ('文字起こし', '音声を元の言語のまま文字に起こしてください。',
         'Transcribe', 'Transcribe this audio in its original language.'),
        ('要約', '音声の内容を一文で要約してください。',
         'Summarize', 'Summarize this audio in one short sentence.'),
        ('言語判定', 'この音声で話されているのは何語ですか？',
         'Language', 'Which language is spoken in this recording?'),
        ('日本語訳', '音声の内容を日本語に訳してください。',
         'Translate to English', 'Translate the speech into English.'),
    ),
    'tooluse': tuple(
        (f'{temp} °C', f'エアコンの温度を{temp}度にしてください',
         f'{temp} °C', f'Set the air conditioner to {temp} degrees Celsius.')
        for temp in (20, 22, 24, 26)
    ),
}


def presets(mode, language):
    for item in PRESETS[mode]:
        yield item[:2] if language == 'ja' else item[2:]
