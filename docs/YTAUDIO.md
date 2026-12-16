# 🎧 YT Audio

**🎧 YT Audio**, in the hub's **🧰 Tools** folder, turns YouTube videos into small audio files on the Pi and plays
them in the browser. The phone downloads only the audio file, not the video, so it uses much less mobile data.

1. Paste a YouTube link (watch, `youtu.be`, Shorts, live recordings, YouTube Music; **Paste** reads the clipboard)
   and choose the quality:
   - **Voice**: 48 kbps mono, about 22 MB an hour. For talks, podcasts and lessons.
   - **Standard**: 96 kbps, about 43 MB an hour.
   - **High**: 128 kbps, about 58 MB an hour.
2. The Pi fetches the audio and converts it. The **In progress** list shows the steps and a progress bar. An hour
   of audio takes about 1-2 minutes to convert.
3. The audio appears in the **Library** with its picture, length, size and who added it. Tap it to play:
   - ↺ 15 s and 30 s ↻ buttons, a seek bar, and speed (1× to 2×, and 0.75×).
   - A sleep timer (15, 30 or 60 minutes, or the end of the track).
   - Lock-screen and headphone controls, and it keeps playing in the background.
   - It goes on to the next track when one ends.
   - **It remembers where each person stopped**, on every device, and finished tracks show ✓ Played.
4. **⬇ Save** downloads the .m4a file, for example on Wi-Fi, to listen offline in the phone's Files app.
   **🗑 Delete** removes it from the Pi. Only the person who added it, or the Admin, can delete it.
5. **Latest conversions**, below the library, lists the last 50 conversions, newest first. Each shows when it
   finished, the quality, the size, who added it, and what became of the file: **▶ In library** (tap to play),
   **🗑 Deleted** or **🧹 Deleted automatically**. Lines older than 180 days are forgotten.

## Automatic cleanup and 📌 Keep

In **Settings**, at the bottom of the page, the Admin can switch on **Automatically delete audio older than 7
days**. It is off at first, and others see the setting but cannot change it.

- When it is on, the Pi checks every hour and deletes audio **added** more than 7 days ago. Switching it on
  deletes the files that are already that old straight away, after the page asks for confirmation and says how
  many files will go.
- **📌 Keep** on a file excludes it from the cleanup. Tap it again to un-keep. The person who added the file, or
  the Admin, can set it.
- While the cleanup is on, each file shows when it will be deleted ("🧹 deleted on 23 Dec"), and kept files show
  "📌 kept". The setting also shows the last cleanup and how many files it deleted.
- Files are only ever deleted by the cleanup or with 🗑 Delete. Switching the cleanup off stops it straight away.

Files never change once made, so the browser may keep them: listening again usually costs no data. Everyone with
access shares one library, and listening positions are kept per person. The page is in Italian or English,
following the phone's language.

## How it works

- [yt-dlp](https://github.com/yt-dlp/yt-dlp) (Unlicense) is the open-source YouTube downloader. It reads the
  video's details, then downloads only the audio stream (`bestaudio`). Since late 2025 it needs a JavaScript
  runtime to answer YouTube's checks, and it uses the Pi's Node.js (`--js-runtimes node`). It is installed with
  pip in `~/Webapp_PNC/yt-audio/venv` as `yt-dlp[default]`, which includes the `yt-dlp-ejs` scripts.
- **ffmpeg** converts the audio to AAC in `.m4a` with "fast start", so it can play while it arrives. iPhone and
  Android browsers play it.
- Downloads run one at a time with a low priority (Nice 10, idle disk access), so the other apps stay quick.
  Interrupted jobs start again when the service restarts.
- Limits: videos up to 6 hours (`YTA_MAX_HOURS`), no live streams or playlists (paste one video at a time), and
  at most 20 jobs waiting. A job does not start when less than 1.5 GB is free on the Pi (`YTA_MIN_FREE_MB`).
- **YouTube changes often.** The user timer `yt-audio-update.timer` updates yt-dlp every Monday at about 04:20.
  If downloads start failing, update it now: `systemctl --user start yt-audio-update`, or re-run the installer.

When a job fails, the page says why and offers **Retry**: private or members-only video, age restriction (yt-dlp
cannot pass it without a YouTube account, and none is used here), "confirm you're not a bot" (YouTube is limiting
the Pi; try again later), network, too long, or a full disk. **Details** shows yt-dlp's message.

Use it for videos you are allowed to listen to this way. YouTube's terms do not allow downloading in general,
apart from content whose owner permits it.

## Files (on the Pi)

`~/Webapp_PNC/yt-audio/` (next to the hub):

| Path | What |
|---|---|
| `.env` | `HUB_SECRET`, written by the hub |
| `venv/` | yt-dlp |
| `library/<track>.m4a`, `.jpg` | the audio files and their small pictures |
| `ytaudio.db` | tracks (with the 📌 Keep flag), jobs and their history, listening positions, settings (SQLite) |
| `work/`, `cache/` | temporary files of the running job and yt-dlp's cache |

## Access

Only through the hub: the app listens on 127.0.0.1:8014 and answers only requests carrying the hub's secret. The
Admin sees it; other people need it ticked in Admin → Access.

## Install and update (on the Pi)

```
cd ~/Webapp_PNC/mini-pineapple && git pull && bash deploy/ytaudio/install.sh
```

No sudo, as long as `ffmpeg`, Node.js 20 or newer and `python3-venv` are installed (they are on the Pi). The
script:

- creates `~/Webapp_PNC/yt-audio` and installs or updates yt-dlp in its `venv`;
- lets the hub register the app in 🧰 Tools;
- installs the user service `yt-audio`, which runs `/usr/bin/python3 ytaudio/app.py` on 127.0.0.1:8014, and the
  weekly `yt-audio-update.timer`;
- checks that the app answers, refuses requests without the hub's secret, and listens on 127.0.0.1 only.

After a `git pull` that changes `ytaudio/`, restart it: `systemctl --user restart yt-audio`.

Tests (on any computer, no network or ffmpeg needed): `python3 ytaudio/tests/test_ytaudio.py`.
