# Clip Desk

A Windows app that turns long videos into short vertical clips with captions. It runs on your own PC, and your videos never leave it.

- Finds the best moments in podcasts, interviews, gaming, vlogs and tutorials
- Follows faces, stacks two speakers, or puts a facecam above gameplay
- Animated word-by-word captions, a heading and colour emoji
- Saves 1080×1920 MP4s, or cut points and caption files for Premiere Pro
- Optional smarter picks from Qwen on your PC (through [Ollama](https://ollama.com)), or from the Claude API

## Install

Download [Clip Desk Setup.exe](https://github.com/Nyldesu/Clip-Desk/raw/main/installer/Clip%20Desk%20Setup.exe) and run it. It isn't signed, so Windows may show a blue warning: choose **More info**, then **Run anyway**.

## Folders

- `app/`: the app itself. `app.py` is the local server, `engine.py` does the video work and `web/index.html` is the screen.
- `launcher/`: the C++ program that becomes `Clip Desk.exe`. It opens the window and starts the app.
- `build/`: scripts that make the Windows installer.
- `installer/`: the finished installer, stored with Git LFS.

## Run from source

Needs Python 3.10 to 3.13.

```
cd app
pip install -r requirements.txt
python app.py
```

It opens in your browser. Settings, previews and the speech model go in `app/data`, which Git ignores.

## Build the installer

On Linux or WSL (Ubuntu):

```
sudo apt install mingw-w64 nsis unzip curl python3-pip
build/build.sh
```

The result is `build/out/Clip Desk Setup.exe`. It isn't signed, so Windows shows a warning when you run it.

## Credits

Speech: NVIDIA Parakeet TDT 0.6B v3 (CC BY 4.0) through sherpa-onnx (Apache 2.0). Laughter: Zipformer audio tagging from icefall (Apache 2.0). Faces: CenterFace (MIT). Emoji: Noto Color Emoji (SIL OFL). Video: FFmpeg (GPL). Caption fonts are renamed copies; their licences are in `app/assets`.

Only clip videos you own or have permission to use.
