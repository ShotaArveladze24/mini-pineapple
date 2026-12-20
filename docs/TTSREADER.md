# 🗣️ TTS Reader

[AndreaBonn/text-to-speech](https://github.com/AndreaBonn/text-to-speech) (GPL-3.0), unchanged, in the hub's
**🧰 Tools** folder: documents and texts read aloud, paragraph by paragraph.

## Using it

- **Scegli file** (PDF, EPUB, DOCX, TXT, Markdown, HTML; up to 50 MB) or **incolla un testo**;
- **Voce e stile**: 7 online voices (Microsoft Edge: Giuseppe, the default, also says English words well; Isabella,
  Elsa, Diego in Italian; Andrew, Ava, Ryan in English) and 1 offline voice (**Paola**, Piper), with 4 styles
  (neutral, newscast, audiobook, slow; online voices only);
- the player: play/pause, stop, previous/next paragraph, repeat, tap the bar to jump. Keys: Space, ← →, R;
- **save as MP3** (the whole document, with chapters);
- the menus are in Italian or English (IT/EN).

The online voices need the Pi to reach Microsoft's speech service (free, no key). When they are not reachable the
app offers Paola. Paola's model (~60 MB) is downloaded from Hugging Face at her first use, into `~/piper-voices`:
the first sentence with her takes a while. The 🍍 Hub button (bottom left) goes back to the apps page.

Every person has their own reader: what one loads is not seen by the others. Documents stay in the Pi's memory
only (nothing saved on disk); a restart of the app clears them. The MP3 progress bar is shared, so two people saving
at the same moment see each other's percentage (the files are right).

## Install and update (on the Pi)

With the auto-update ([AUTOUPDATE.md](AUTOUPDATE.md)) it is installed by itself, once (task
`2026-12-20-install-ttsreader`; the first install takes a few minutes). By hand:

```
cd ~/Webapp_PNC/mini-pineapple && git pull && bash deploy/ttsreader/install.sh
```

No sudo, but ffmpeg is needed (`sudo apt install ffmpeg`, already there for YT Audio) and pandoc is optional
(`sudo apt install pandoc`, better Markdown). The script downloads the app into `~/Webapp_PNC/tts-reader`, installs
its Python packages in `venv/` there (without its test tools), lets the hub register it (shared secret in `.env`),
and installs the user service `tts-reader`: `deploy/ttsreader/serve.py` with waitress on 127.0.0.1:8017. Give other
people access in Admin → Access. Re-run the same command to update to the latest version.

`serve.py` does not change the app; it only:
- answers only the hub (the `X-Hub-Secret` header), so nobody else on the network can use it;
- gives each hub user their own reader (the app was made for one person) and shares Paola's model among them;
- allows inline styles in the app's Content-Security-Policy, so the floating 🍍 Hub button keeps its look.

Logs: `journalctl --user -u tts-reader -n 50`.
