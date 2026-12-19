# ailia LLM Talk

Linux ARM64 向けのオフラインデモです。[ailia-models-kotlin の neuron ブランチ](https://github.com/ailia-ai/ailia-models-kotlin/tree/c38be5f) に合わせて、最初の設定画面で6種類のデモを選べます。初期選択は **Voice Agent** です。カードを選んで「開始」を押します。モデルとバックエンドは「詳細設定」で変更できます。

| デモ | 入力と操作 | 読み込むモデル |
|---|---|---|
| Voice Agent | マイクで話しかける、または合成音声でテスト | Whisper、Silero VAD、Gemma 4、mmproj、GPT-SoVITS（読み上げまたはテスト時） |
| LLM | テキストで会話 | Gemma 4 |
| VLM | サンプル画像、画像ファイル、カメラ撮影のいずれかを選び、画像について質問 | Gemma 4、mmproj |
| ALM | サンプル音声、WAV、マイク録音（最長15秒）のいずれかを選び、音声について質問 | Gemma 4、mmproj |
| Tool Use | テキストでエアコンの設定温度を変更。関数の実行結果を表示 | Gemma 4 |
| Speech2Text | マイクの連続認識、サンプル音声、または16ビットPCM WAVの文字起こし | Whisper、Silero VAD |

テキスト入力では、質問を編集して Enter または「送信」で実行します。VLM と ALM は最初の質問にだけメディアを添付します。同じ画像や音声について続けて質問できます。「新しい会話」でモデルを開いたまま履歴を消去できます。LLM・VLM・ALM・Tool Use には各4個のプリセットがあります。矢印付きのボタンを押すとそのまま実行し、入力途中の文章は残ります。TTFT は質問処理開始から最初の空でない生成差分を取得するまでの時間です。

- VLM と ALM は「ファイル変更」で入力を差し替えられます。「撮影」「録音開始」はカメラまたはマイクを設定画面で選んだ場合に表示されます。撮影・録音はボタンを押して開始します。新しい入力の読み込みが成功すると会話をリセットします。録音は最長15秒です。音声は「再生」で確認できます（`--mute` 指定時を除く）。
- Speech2Text はマイク入力の一時停止と再開、ファイル入力の連続処理に対応します。「保存」で認識結果を UTF-8 テキストに書き出せます。Speech2Text のサンプルは英語のため言語を自動判定します。

![Genio 520 での発話画面](docs/voice-agent.png)

## 実行環境

- Python 3.11 以降、Tk、NumPy、Pillow、PulseAudio 互換サーバー（PipeWire も可）
- ailia Speech 1.7.0、ailia LLM 1.6.0、ailia Voice 1.7.0 の Linux ARM64 用ライブラリ、対応する依存ライブラリとヘッダー、有効なライセンス
- 対象デバイス用の Neuron Adapter または QNN ランタイム、本体と ABI が一致する各 SDK のプラグイン。Genio 520 では AR1/AR32 を保持する修正版 Speech と DMA 対応 Voice を使います。
- Debian 13 の例

```sh
sudo apt install g++ python3-tk python3-numpy python3-pil libpulse0 pulseaudio-utils fonts-noto-cjk
# カメラを使う場合
sudo apt install gstreamer1.0-tools gstreamer1.0-plugins-good gstreamer1.0-plugins-base
```

## セットアップ

リポジトリ直下で実行します。SDK_INCLUDE に ailia.h、ailia_call.h、ailia_audio.h、ailia_tokenizer.h、ailia_speech.h、ailia_speech_util.h、ailia_voice.h、ailia_voice_util.h を配置します。SDK 本体は再配布していません。

```sh
export SDK_INCLUDE="$PWD/sdk/include"
export LD_LIBRARY_PATH="$PWD/sdk/speech:$PWD/sdk/voice:$PWD/sdk/llm"
# 必要なら AILIA_SPEECH_NEURON_PLUGIN_PATH と AILIA_VOICE_NEURON_PLUGIN_PATH に修正版 .so の絶対パスを指定
./build.sh
python3 prepare_assets.py
```

SDK のコールバック構造体を生成する小さな共有ライブラリをビルドします。実行時も LD_LIBRARY_PATH とプラグイン設定が必要です。ライセンスは Linux の標準配置先 ~/.shalo/AILIA.lic を使用します。

### モデルの配置例

Genio 520 の標準構成です。変換済みの各モデルを models に配置します。prepare_assets.py は辞書、補助モデル、Kotlin 版のサンプル画像と音声を assets に取得します。既存環境でサンプルだけを追加するには `python3 prepare_assets.py --samples-only` を実行してください。起動時のネットワークアクセスはありません。

```text
models/
  whisper-medium-mt8391-int16.neuron
  gemma4-e2b-mt8391-int16-mtp.neuron
  gemma4-e2b-mt8391-int16-mtp-assistant.neuron
  gemma4-e2b-mt8391-int16-mmproj.neuron
  gpt_sovits_v2_pro_mt8391_int16.neuron
assets/
  person.jpg
  demo.wav
  silero_vad_v6_2.onnx
  user.dict
  g2p_en/                       # 英語の読み上げ用辞書と G2P モデル
  dict/                         # Open JTalk UTF-8 辞書の展開先
  host/
    t2s_encoder.onnx
    cnhubert.onnx
    sv.onnx
```

Silero VAD は [v6.2](https://storage.googleapis.com/ailia-models/silero-vad/silero_vad_v6_2.onnx) を使います。日本語の参照音声には同梱の reference_audio_captured_by_ax.wav を使用します。参照特徴を一度抽出し、合成スレッド上で常駐するモデルに渡します。MTP オフでは assistant ファイルは不要です。mmproj は Voice Agent、VLM、ALM で開きます。

QNN の標準構成は sm7635 です。ファイル名中の mt8391 を sm7635 に、拡張子を .qnn に変えた名前の **QNN 用に変換されたパッケージ** を配置します。Gemma は Kotlin 版の -v1.6.0.qnn 形式にも対応します。別の SoC を指定する場合は各 SDK とモデルの対応を確認してください。

## 使い方

設定画面右上の **English / 日本語** で表示言語を切り替えられます。起動時は OS の言語設定（LC_ALL、LC_MESSAGES、LANGUAGE、LANG の順）が日本語の場合のみ日本語、それ以外は英語で表示します。設定画面に戻っても選択は維持され、アプリを再起動すると OS の設定に戻ります。プリセットは表示言語に合わせて切り替わります。認識言語・テスト文・明示した `--query` は変わりません。

Use **English / 日本語** in the upper right of the setup screen to change the interface language. The app starts in Japanese only for a Japanese system locale. Speech recognition and the Japanese conversation prompt are independent of this setting.

```sh
python3 main.py
python3 main.py --mode llm --headless --query 'こんにちは'
python3 main.py --mode vlm --input photo.jpg --headless --query '何が写っていますか？'
python3 main.py --mode alm --input audio.wav --headless --query 'この音声を要約してください'
python3 main.py --mode tooluse --headless --query 'エアコンを20度にして'
python3 main.py --mode speech2text --input assets/demo.wav --language auto --headless
python3 main.py --mode voiceagent --start
python3 main.py --backend neuron --neuron-soc mt8391 --whisper large-v3-turbo --start
python3 main.py --backend qnn --qnn-soc sm7635 --switching
python3 main.py --headless --query 'こんにちは。自己紹介をしてください。' --query '一足す一はいくつですか。'
python3 -m unittest discover -s tests
# 実機で標準2問の認識文と応答を検証
python3 -m tests.board
```

- VLM は `--camera /dev/video2`、ALM は `--mic` で実入力に切り替えられます。どちらも未指定ならサンプルを使います。Speech2Text は `--input` 省略時にマイクを使います。画面の「録音終了」で ALM の録音を早く切り上げられます。
- テキスト入力のヘッドレス実行では `--query` を繰り返すと同じ会話を続けられます。Voice Agent の `--query` は音声合成によるテスト入力です。

### Voice Agent の操作

- 設定画面で音声認識・テキスト生成・音声合成を個別に選択できます。CLI は --speech、--llm、--voice が --backend に優先します。--models と --assets で配置先を変更できます。
- Whisper Medium / Large V3 / Large V3 Turbo、日本語または自動判定。Gemma 4 E2B は MTP オン、E4B はオフが初期値です。QNN の E4B ではメモリ消費を抑えるため応答の音声合成を無効にします。Graph Switching は QNN のみに適用します。
- マイク入力は Silero VAD の閾値 0.5、発話 0.25 秒、終端無音 1 秒で自動送信します。再生後 400 ms は除外します。中央のボタンで手動送信または中断、右下の × または Esc で終了、F11 で全画面です。マイクを指定する場合は pactl list short sources で名前を調べて --source に渡します。
- テストでは質問を1行ずつ合成して再生し、その PCM を VAD と Whisper に渡します。テスト質問の合成時だけ GPT-SoVITS の top_k を 1 にし、応答の合成には SDK の既定値を使います。質問文字列を直接 Gemma に渡す経路はありません。--mute は実機への再生を省きます。テストを中止するとマイクを勝手に開かずテスト完了状態になります。
- 温度設定はアプリ内のシミュレーションです。写真撮影はカメラを選択した場合だけ有効です。--camera /dev/video2 のように V4L2 のデバイスを指定できます。写真はメモリ上で縮小し、元の会話ターンとともに破棄します。
- 直近4ターンを保持します。生成中に speak の文字列を取り出し、句読点で区切って合成専用スレッドへ送ります。PulseAudio の再生ストリームは初回出力時に開き、同じサンプルレートなら句やターンをまたいで再利用します。応答の末尾で再生完了を待ち、中断時は残りを破棄します。再生専用スレッドは最初のクリップから再生し、待ち行列は最大2クリップです。音声合成のネイティブ呼び出し中に中断した場合、その呼び出しが終了してから次の認識に入ります。
- Genio 520 で Neuron を検証しました。QNN の実機、物理マイク・カメラは未検証です。別の AI モデルを CPU で代用する処理はありません。

## 従来の英会話デモ

Windows / macOS 版は従来どおり requirements.txt を使います。macOS は先に brew install portaudio を実行してください。

```sh
pip3 install -r requirements.txt
python3 main.py --legacy
```
