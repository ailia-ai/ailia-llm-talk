# ailia LLM Talk

ailia LLM Talk は、AI と声で英会話を練習できるサンプルアプリです。マイクで話すと、ailia Speech が音声を文字に変換し、ailia LLM が返答を生成し、ailia Voice が読み上げます。モデルと辞書をダウンロードした後は、オフラインで会話できます。

英会話のほか、日本語での対話、画像や音声についての質問、音声認識だけの実行にも対応しています。

![Voice Agent の会話画面](docs/voice-agent.png)

## 英会話を始める

1. `python main.py` で起動し、初期選択の **Voice Agent** を開きます。
2. 「詳細設定」で「音声認識の言語」を「英語」にして「開始」を押します。
3. マイクに向かって、たとえば “Let's practice ordering coffee. You are the barista.” と話しかけます。返事を聞いて、注文を続けてみてください。

画面右上の **English / 日本語** で表示言語を切り替えられます。初回表示は OS が日本語なら日本語、それ以外は英語です。表示言語と音声認識の言語は個別に設定できます。

マイクを使わずに試すには「詳細設定」でテストを有効にし、質問を1行ずつ入力します。質問を合成音声に変換してから認識するので、マイク入力と同じように認識文と返答を確認できます。

## デモの選択

| モード | 使い方 |
|---|---|
| Voice Agent | マイクで対話します。中央のボタンで発話を送信したり、応答を中断したりできます。 |
| LLM | テキストで会話します。英文の添削や言い換えにも使えます。 |
| VLM | サンプル画像、画像ファイル、カメラで撮った写真について質問します。 |
| ALM | サンプル音声、WAV ファイル、マイク録音（最長15秒）について質問します。 |
| Tool Use | 話し言葉でアプリ内のエアコンの設定温度を変更し、関数の実行結果を確認します。 |
| Speech2Text | マイク入力や16ビット PCM WAV を文字起こしし、結果をテキストファイルに保存できます。 |

LLM、VLM、ALM、Tool Use はプリセットをクリックするだけでも試せます。VLM と ALM では、同じ画像や音声について続けて質問できます。「新しい会話」で履歴を消去します。

## セットアップ

Python 3.11 以降、Tk、C++17 対応コンパイラ、ailia Speech 1.7.0、ailia LLM 1.6.0、ailia Voice 1.7.0 と有効なライセンスを用意してください。SDK とモデルはリポジトリに含まれていません。

### 1. 実行環境を用意する

- **Windows x64** — Visual Studio の「C++ によるデスクトップ開発」をインストールし、x64 Native Tools Command Prompt で実行します。
- **macOS** — Xcode Command Line Tools と Tk を含む Python を使います。
- **Linux x86_64 / ARM64** — マイク入力と再生には PulseAudio または PipeWire の PulseAudio 互換機能を使います。Debian では次のパッケージをインストールします。

```sh
sudo apt install g++ python3-tk python3-venv libpulse0 pulseaudio-utils fonts-noto-cjk
# /dev/video0 などのカメラを使う場合
sudo apt install gstreamer1.0-tools gstreamer1.0-plugins-good gstreamer1.0-plugins-base
```

リポジトリ直下で仮想環境を作り、有効にします。

```sh
python -m venv .venv
# Windows（コマンドプロンプト）
.venv\Scripts\activate.bat
# macOS / Linux
source .venv/bin/activate
```

macOS や Linux で `python` が見つからない場合は、仮想環境を作るときに `python3` を使ってください。

### 2. SDK を配置する

リポジトリ直下に `sdk` を作り、3製品の配布物の `cpp` ディレクトリから次のファイルをまとめて配置します。Python と同じアーキテクチャのバイナリを使ってください。

- ヘッダーは `ailia.h`、`ailia_call.h`、`ailia_audio.h`、`ailia_tokenizer.h`、`ailia_speech.h`、`ailia_speech_util.h`、`ailia_voice.h`、`ailia_voice_util.h` です。
- Windows は DLL とインポートライブラリ（`.lib`）、macOS は `.dylib`、Linux は `.so` と各依存ライブラリを配置します。Linux ARM64 用バイナリは `cpp/prebuilt/linux/arm64-v8a` にあります。
- SDK を別の場所に置く場合は環境変数 `AILIA_SDK` にそのディレクトリを指定します。ヘッダーだけ別の場所に置く場合は `SDK_INCLUDE` を指定します。

Linux ではビルド時と実行時にライブラリの検索先を設定します。

```sh
export LD_LIBRARY_PATH="$PWD/sdk${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
```

### 3. ビルドと起動

Windows、macOS、Linux で CPU を使って6モードを試す手順です。初回のモデル取得には数 GB の空き容量とインターネット接続が必要です。

```sh
python -m pip install -r requirements.txt
python build.py
python prepare_assets.py --cpu
python main.py --backend cpu
```

`build.py` は Speech と Voice のコールバックを接続する共有ライブラリを作成します。SDK を更新したときは再ビルドしてください。マイクとカメラを使う場合は OS のアクセス許可を確認してください。

標準の CPU 構成では Whisper Medium と GPT-SoVITS V2 Pro の ONNX、Gemma 4 E2B の GGUF を `models` に配置します。辞書や補助モデル、サンプル画像と音声の保存先は `assets` です。軽量な音声認識モデルを試す場合は、取得時と起動時の両方で同じモデルを指定します。

```sh
python prepare_assets.py --cpu --whisper tiny
python main.py --backend cpu --whisper tiny
```

## NPU を使う場合

SDK に対応するプラグインと端末のランタイムを用意します。デモを選んで「開始」を押すと、選択したモードに足りない NPU モデルと補助ファイルを自動でダウンロードします。画面を開いただけではダウンロードしません。初回はインターネット接続と数 GB の空き容量が必要です。

```sh
# MediaTek Genio 520
python main.py --backend neuron --neuron-soc mt8391

# Qualcomm SM7635
python main.py --backend qnn --qnn-soc sm7635
```

モデルは `models`、辞書やサンプルは `assets` に保存されます。次回からは保存済みのファイルを使います。同名の既存モデルは上書きしないため、旧版を更新する場合は別の保存先を `--models` で指定してください。

### オフラインで使うための事前ダウンロード

接続できる環境で次のいずれかを実行すると、6モード分をまとめて取得できます。標準構成は Whisper Medium、Gemma 4 E2B、GPT-SoVITS V2 Pro です。

```sh
python prepare_assets.py --neuron --neuron-soc mt8391
python prepare_assets.py --neuron --neuron-soc mt6991
python prepare_assets.py --qnn --qnn-soc sm7635
```

`--mode` を指定すると、そのモードで使うモデルだけを取得します。起動時に `--offline` を付けると、不足ファイルがあってもダウンロードしません。たとえば Genio 520 で音声認識だけを試す場合は次のように実行します。

```sh
python prepare_assets.py --neuron --mode speech2text --whisper tiny
python main.py --backend neuron --mode speech2text --whisper tiny --offline
```

事前取得と起動で `--whisper`、`--gemma`、`--mtp` / `--no-mtp`、SoC、保存先を揃えてください。Neuron の既定値は `mt8391`、QNN は `sm7635` です。

「詳細設定」で音声認識、テキスト生成、音声合成の実行先を個別に選べます。コマンドラインでは `--speech`、`--llm`、`--voice` が `--backend` より優先されます。MTP は E2B で有効、E4B で無効です。`--no-mtp` なら assistant は不要です。mmproj は Voice Agent、VLM、ALM で使います。QNN の E4B ではメモリ消費を抑えるため、応答の読み上げを無効にします。

## コマンドラインで試す

```sh
python main.py --headless --language en --query "Please help me practice English."
python main.py --mode llm --headless --query "How can I politely order coffee?"
python main.py --mode vlm --input photo.jpg --headless --query "What do you see?"
python main.py --mode alm --input audio.wav --headless --query "Summarize this recording."
python main.py --mode tooluse --headless --query "エアコンを20度にして"
python main.py --mode speech2text --input assets/demo.wav --language auto --headless
```

- `--query` を繰り返すと同じ会話を続けられます。`--mute` は音声合成を行い、再生だけを省きます。
- `--camera 0` で既定のカメラを指定できます。Linux では `--camera /dev/video0` も使用できます。ALM でマイク録音を使う場合は `--mic` を指定します。
- `--models` と `--assets` でモデルと補助ファイルの場所を変更できます。その他のオプションは `python main.py --help` で確認できます。
