# ailia LLM Talk

ailia LLM Talk は、AI と声で英会話を練習できるサンプルアプリです。マイクで話すと、ailia Speech が音声を文字に変換し、ailia LLM が返答を生成し、ailia Voice が読み上げます。モデルと辞書をダウンロードした後は、オフラインで会話できます。

英会話のほか、日本語での対話、画像や音声についての質問、音声認識だけの実行にも対応しています。

![Voice Agent でカフェの注文を英語で練習する画面](docs/voice-agent.png)

## 英会話を始める

1. `python main.py` で起動し、初期選択の **Voice Agent** を開きます。
2. 「詳細設定」で「音声認識の言語」を「英語」にして「開始」を押します。
3. マイクに向かって、たとえば “Let's practice ordering coffee. You are the barista.” と話しかけます。返事を聞いて、注文を続けてみてください。

画面右上の **English / 日本語** で表示言語を切り替えられます。起動時の表示言語は日本語です。音声認識の初期設定は English では自動判定、日本語では日本語です。詳細設定や `--language` で指定した認識言語は、表示言語を切り替えても維持されます。

Voice Agent の「対話モード」は **Talk** が初期設定です。Talk は通常のテキスト応答を順に読み上げます。**Agent** は関数呼び出しを使い、カメラでの撮影やデモ用エアコンの温度変更にも対応します。

Voice Agent は開始時にマイクと再生デバイスを開き、セッション終了まで維持します。モデルの準備中や AI の応答中にマイクが拾った音声は、次の質問には使いません。

マイクを使わずに試すには「詳細設定」でテストを有効にし、質問を1行ずつ入力します。質問を合成音声に変換してから認識するので、マイク入力と同じように認識文と返答を確認できます。

## デモの選択

| モード | 使い方 |
|---|---|
| Voice Agent | マイクで対話します。中央のボタンで発話を送信したり、応答を中断したりできます。 |
| LLM | テキストで会話します。英文の添削や言い換えにも使えます。 |
| VLM | サンプル画像、画像ファイル、カメラで撮った写真について質問します。 |
| ALM | サンプル音声、WAV ファイル、マイク録音（最長15秒）について質問します。 |
| Tool Use | 話し言葉でアプリ内のエアコンの設定温度を変更し、関数の実行結果を確認します。 |
| Speech2Text | マイクの音声をリアルタイムで文字起こしします。16ビット PCM WAV の読み込みやテキストの保存にも対応しています。 |

LLM、VLM、ALM、Tool Use はプリセットをクリックするだけでも試せます。VLM と ALM では、同じ画像や音声について続けて質問できます。「新しい会話」で履歴を消去します。

## セットアップ

Tk を含む Python 3.11 以降と、有効な ailia ライセンスを用意してください。リポジトリ直下で次のコマンドを実行します。

```sh
python -m pip install -r requirements.txt
python main.py
```

初回はインターネット接続と数 GB の空き容量が必要です。デモを開始すると、必要なモデルは `models` に、辞書やサンプルは `assets` にダウンロードされます。次回からは保存済みのファイルを使います。

CPU で音声合成する場合、旧版の同名ファイルとの混在を避けるため、GPT-SoVITS V2 Pro のデコーダーと VITS は `models/gpt-sovits-v2-pro/` に保存します。更新後、このフォルダにモデルが揃っていない場合は、初回のみ `--offline` を外して起動してください。

Linux でマイクとスピーカーを使うには PulseAudio または PipeWire の PulseAudio 互換機能が必要です。Debian での追加パッケージは次のとおりです。

```sh
sudo apt install python3-tk libpulse0 pulseaudio-utils fonts-noto-cjk
# カメラを使う場合
sudo apt install gstreamer1.0-tools gstreamer1.0-plugins-good gstreamer1.0-plugins-base
```

## Speech2Text で文字起こしする

マイク、サンプル、WAV ファイルのいずれかを選び、認識画面の「開始」を押します。ファイルを変更した後も「開始」を押すまで認識は始まりません。話した言語のまま、認識途中の文が画面の末尾に表示されます。マイク入力では、確定した文に開始・終了時刻が付きます。「停止」を押すと残りの音声も処理し、もう一度「開始」を押すと新しい録音を開始します。コピーと保存の対象は確定した文です。

## NPU を使う場合

通常どおり `python main.py` で起動します。ailia Speech、ailia LLM、ailia Voice がそれぞれ取得した SoC 名に応じて、MediaTek では Neuron、Qualcomm では QNN のモデルを自動選択します。詳細設定では製品ごとに CPU と NPU を切り替えられます。対応する SoC 名を取得できない製品は CPU のみ使用できます。すべて CPU で実行する場合は `--backend cpu` を指定します。

## コマンドラインで試す

```sh
python main.py --headless --language en --query "Please help me practice English."
python main.py --mode llm --headless --query "How can I politely order coffee?"
python main.py --mode vlm --input photo.jpg --headless --query "What do you see?"
python main.py --mode alm --input audio.wav --headless --query "Summarize this recording."
python main.py --mode tooluse --headless --query "エアコンを20度にして"
python main.py --mode speech2text --input assets/demo.wav --language auto --headless
```

- `--voice-mode talk` は SDK 既定の生成温度で対話します。`--voice-mode agent` は生成温度を 0 に設定し、`speak` で応答します。
- `--query` を繰り返すと同じ会話を続けられます。`--mute` は音声合成を行い、再生だけを省きます。
- `--camera 0` で既定のカメラを指定できます。Linux では `--camera /dev/video0` も使用できます。ALM でマイク録音を使う場合は `--mic` を指定します。
- `--models` と `--assets` でモデルと補助ファイルの場所を変更できます。その他のオプションは `python main.py --help` で確認できます。

## Linux のアプリ一覧に登録する

Genio 520 の Debian デスクトップで、ログイン中のユーザーのアプリ一覧に登録する手順です。リポジトリのルートで、依存パッケージをインストールした Python 環境を有効にして実行します。仮想環境が `.venv` にある場合は、先に `source .venv/bin/activate` を実行してください。

```sh
app_dir="$PWD"
python_bin="$(python -c 'import sys; print(sys.executable)')"
apps="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
mkdir -p "$apps"
cat > "$apps/ailia-llm-talk.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=ailia LLM Talk
Exec="$python_bin" "$app_dir/main.py"
Path=$app_dir
Icon=$app_dir/images/ailia.jpg
StartupWMClass=Ailiallmtalk
Terminal=false
Categories=AudioVideo;Audio;
EOF
```

アプリ一覧で「ailia LLM Talk」を検索し、赤い ailia アイコンから起動します。リポジトリや Python 環境を移動した場合は、移動先で登録し直してください。

GNOME でアイコンが見つからない場合は、Super + A でアプリ一覧を開き、次のページも確認してください。検索にも表示されない場合は、同じ端末で次のコマンドを実行して登録内容と起動を確認します。

```sh
desktop-file-validate "$apps/ailia-llm-talk.desktop"
update-desktop-database "$apps"
gtk-launch ailia-llm-talk
```

最初の2つのコマンドには `desktop-file-utils` が必要です。起動できても一覧に反映されない場合は、作業を保存してからログインし直してください。

Desktop フォルダにも追加する場合は、同じ端末で続けて実行します。

```sh
launcher="$(xdg-user-dir DESKTOP)/ailia-llm-talk.desktop"
install -m 755 "$apps/ailia-llm-talk.desktop" "$launcher"
gio set "$launcher" metadata::trusted true
```

GNOME でデスクトップアイコンの表示が無効な場合も、アプリ一覧から起動できます。
