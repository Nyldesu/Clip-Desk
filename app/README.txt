CLIP DESK
Turns long videos into short vertical clips. Everything runs on this computer.

START
1. Run Clip Desk Setup.exe. Windows asks for permission, because it installs to Program Files.
   If you see a blue warning, choose More info, then Run anyway. It appears because the app isn't
   signed by a registered publisher.
2. Open Clip Desk from the desktop or the Start menu.
3. Your first video also downloads the speech model (about 490 MB, once). You can download it
   sooner in Settings, AI models.
If you used the zip version, open Settings, Storage, An older Clip Desk folder to bring over your
videos, settings and speech model.
If the app's own window doesn't open, Clip Desk opens in your browser instead.

USE
1. Choose File, Add a video. Pick the clip length and caption style, then select Find clips.
2. Select a clip to preview it. Click words in the transcript to move the start or end,
   or to correct a word in the captions. Untick clips you don't want.
3. Select Save clips and choose a folder. To always use the same one, open Settings, Media and saving.

HEADING
Paste your text into Heading and it appears at the top of the clip. Set its size, position, font,
colour, background and side, and whether it stays for the whole clip or the first 3 seconds.
Press Enter to start a new line. For emoji, press Windows + . (full stop) or paste them.
"Use this heading on every clip" copies it to the other clips. Your next video starts with the
same style and an empty heading.

CAPTIONS
Pick a style, size, position, animation, font and colours for each clip. Automatic position keeps
captions clear of faces in stacked and gaming layouts. "Use these captions on every clip" copies
them to the other clips and remembers them for your next video.
To put an emoji above a caption, choose "Click a word to fix it", select the word and add the
emoji after it.
The app follows your Windows light or dark setting. Settings, Appearance changes that.

UPDATING
Close Clip Desk and run the new Clip Desk Setup.exe. Your videos, settings and models are kept.

WHERE THINGS ARE
The app is in Program Files. Windows doesn't let apps save files there, so your settings, previews
and speech model are in your own account, in %LOCALAPPDATA%\Clip Desk.

PREMIERE
Send kept clips to Premiere saves "Premiere cut points.xml" and a caption file (.srt) per clip.
In Premiere, use File > Import on the .xml. Each clip opens as its own sequence at the original
size, ready for Auto Reframe. Don't move the original video, or Premiere will ask you to relink it.

BETTER PICKS (OPTIONAL)
Built-in scoring is free and offline. For picks that follow the story, use Qwen, a free AI model
that runs on this PC:
1. Install Ollama from https://ollama.com/download/windows and open it.
2. In Clip Desk, open Settings, AI models, and select Download beside Qwen 3.5 4B.
3. When it finishes, select Use this.
Without a graphics card Qwen can add minutes to a long video. You can choose built-in scoring for
any video before you start, or skip the AI while it is reading. If Qwen fails, built-in scoring is used.
You can also use a Claude API key, which is charged per video. Only the transcript is sent, never the
video. The key is stored as plain text in settings.json, so don't share that file.

SAVING FASTER
Clip Desk uses NVIDIA, Intel or AMD graphics to save clips when a test encode works, and the
processor otherwise. Settings shows which one is in use.

LANGUAGES
English and 24 other European languages. It does not understand Mandarin, Malay, Tamil,
Japanese or Korean speech; those videos can still be clipped by sound and movement.

REMOVE IT
Open Windows Settings, Apps, Installed apps, and uninstall Clip Desk. It asks whether to delete your
settings, previews and speech model too. Clips you've saved always stay.

Only clip videos you own or have permission to use.

CREDITS
Speech: NVIDIA Parakeet TDT 0.6B v3 (CC BY 4.0) through sherpa-onnx (Apache 2.0).
Laughter and cheering: Zipformer audio tagging from icefall (Apache 2.0).
Faces: CenterFace, from deface (MIT). Fonts: Montserrat, Poppins, Archivo Black, Anton, Bebas Neue,
Bangers and Inter (SIL Open Font License); Luckiest Guy (Apache 2.0). Caption fonts are renamed copies.
