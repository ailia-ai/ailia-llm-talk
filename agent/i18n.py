"""Display strings only. SDK settings, test utterances and chat stay independent."""
import os
import re


def system_language(env=None):
    """Read the Linux session's message locale, never the numeric or encoding locale."""
    env = os.environ if env is None else env
    for key in ('LC_ALL', 'LC_MESSAGES', 'LANGUAGE', 'LANG'):
        value = env.get(key, '').split(':')[0].strip()
        if value:
            return 'ja' if re.split(r'[-_.@]', value)[0].lower() == 'ja' else 'en'
    return 'en'


EN = {
    '再録音': 'Record again', '再撮影': 'Retake',
    '詳細設定': 'Advanced settings', '音声で会話': 'Talk by voice', 'テキストで会話': 'Chat by text',
    '画像について質問': 'Ask about images', '音声について質問': 'Ask about audio',
    'エアコンを操作': 'Control virtual AC', '音声を文字に': 'Transcribe speech',
    '新しい会話': 'New chat', '録音開始': 'Record', '撮影': 'Capture', '再生': 'Play',
    'ファイル変更': 'Open file', '再生中': 'Playing', '入力準備': 'Select input',
    '一時停止': 'Pause', '一時停止中': 'Paused', '再開': 'Resume', '完了': 'Done',
    'コピー': 'Copy', 'コピー済み': 'Copied', '保存': 'Save', 'クリア': 'Clear',
    '質問例': 'Example', 'こんにちは！': 'Hello!', '俳句を作って': 'Write a haiku',
    '虹の仕組みを教えて': 'Explain rainbows', 'この画像には何が写っていますか？': 'What is in this image?',
    '主な色は？': 'Main colors?', '背景を説明して': 'Describe the background',
    '何語ですか？': 'Which language?', '文字に起こして': 'Transcribe it',
    '冷房を24度にして': 'Set AC to 24°C', '26度に変更して': 'Change it to 26°C',
    'WAVを読み込めません': 'Cannot read WAV file', '入力を確認してください': 'Check your input',
    '16ビットPCMのモノラルまたはステレオWAVを選択してください': 'Choose a mono or stereo PCM16 WAV file.',

    'デモ': 'Demo',
    '入力': 'Input',
    'マイク': 'Mic',
    'サンプル': 'Sample',
    'カメラ': 'Camera',
    'ファイル': 'File',
    'ファイルを選択': 'Choose file…',
    'テキストで Gemma 4 と会話します。': 'Chat with Gemma 4 using text.',
    'デモ用エアコンの設定温度を変更できます。': 'Ask Gemma 4 to adjust the simulated air conditioner.',
    '画像を選ぶか、カメラで撮影して質問します。': 'Ask questions about an image or a camera snapshot.',
    '音声について質問します。マイクは最大15秒間録音します。': 'Ask questions about a WAV file or record up to 15 seconds with the mic.',
    'マイクまたは WAV ファイルの音声を文字にします。': 'Transcribe speech from a microphone or WAV file.',
    '入力された音声の内容を説明してください': 'Describe the contents of this audio.',
    'エアコンの温度を20度にしてください': 'Set the air conditioner to 20 degrees Celsius.',
    '設定': 'Settings',
    '送信': 'Send',
    '録音中': 'Recording',
    '録音終了': 'Finish recording',
    '停止': 'Stop',
    '入力待ち': 'Ready',
    '中止しました': 'Cancelled',
    '音声が検出されませんでした': 'No speech detected.',
    '話しかけると応答します。約1秒間の無音で自動送信します。':
        'Speak to begin. A one-second pause sends your message.',
    '音声認識モデル': 'Speech recognition model',
    '音声認識のバックエンド': 'Speech recognition backend',
    '音声認識の言語': 'Recognition language',
    '日本語': 'Japanese',
    '自動判定': 'Auto-detect',
    'テキスト生成のバックエンド': 'Text generation backend',
    '撮影に使うカメラ': 'Camera',
    '許可しない': 'Off',
    'MTP（生成の高速化）': 'MTP (faster generation)',
    '応答を読み上げる': 'Read responses aloud',
    'テスト：GPT-SoVITS 合成音声': 'Test with synthesized speech (GPT-SoVITS)',
    '使えるツール': 'Available tools',
    '「エアコンを20度にして」  サンプル内の設定変更\n「写真を撮影してください」  許可したカメラで撮影':
        'Adjust the simulated air conditioner temperature.\nTake a photo with the selected camera.',
    '開始': 'Start',
    '準備中': 'Preparing',
    '音声待機中': 'Listening',
    'テスト音声を合成中': 'Synthesizing test audio',
    '次のテスト音声を待機中': 'Waiting for test audio',
    'テスト音声を再生中': 'Playing test audio',
    '音声認識中': 'Transcribing',
    '考え中': 'Thinking',
    '音声合成中': 'Synthesizing speech',
    '発話中': 'Speaking',
    '中止中': 'Cancelling',
    'テスト完了': 'Test complete',
    '終了中': 'Ending session',
    'エアコン': 'AC',
    'テスト音声を1行以上入力してください': 'Enter at least one test phrase.',
    'テスト音声を認識できませんでした': 'Could not transcribe the test audio.',
    '無音区間でVADが作動しました': 'The voice detector triggered during silence.',
    'Silero VADがテスト音声の終了を検出できませんでした': 'Silero VAD did not detect the end of the test audio.',
    'マイクがありません。USBマイクを接続するかテスト入力を選んでください。':
        'No microphone found. Connect a USB microphone or select synthesized test speech.',
    'マイク入力が停止しました': 'Microphone input stopped.',
    '音声を再生できません': 'Could not play audio.',
    'カメラが許可されていません': 'Camera access is disabled.',
    '設定温度は有限の数値で指定してください': 'Enter a finite temperature.',
    '対話がコンテキストに収まりません': 'The conversation exceeds the context window.',
    '応答が空でした': 'The assistant returned an empty response.',
    'ツールの呼び出しが上限に達しました': 'Tool call limit reached.',
    'モデルがありません': 'Model not found',
    'Whisperの入力が未処理です': 'Whisper has unprocessed input.',
    '音声合成結果が空かモノラルではありません': 'Expected non-empty mono speech audio.',
}


def translate(text, language):
    if language == 'ja':
        return text
    key, sep, detail = text.partition(': ')
    return EN.get(key, key) + sep + detail
