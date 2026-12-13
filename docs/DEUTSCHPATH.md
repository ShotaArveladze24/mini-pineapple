# DeutschPath behind Pineapple Hub

[DeutschPath](https://github.com/sjelodari/DeutschPath) (Saber Jelodari, AGPL-3.0 for non-commercial use) is a German
learning app: a PDF book reader with word and grammar analysis, spaced-repetition vocabulary, a grammar roadmap,
cases, AI conversation scenarios and writing feedback. Its AI is Google Gemini. The hub opens it as
**🇩🇪 DeutschPath**, in the **📚 Knowledge** folder.

```
hub 127.0.0.1:8100 ──▶ serve.py 127.0.0.1:8007 ──┬─ /dpapi/… ──▶ backend  (FastAPI) 127.0.0.1:8107  user service deutschpath-api
                       (user service deutschpath) └─ the rest ──▶ frontend (Next.js) 127.0.0.1:8207  user service deutschpath-web
```

DeutschPath is made for one person on their own computer. `deploy/deutschpath/install.sh` installs it in
`~/Webapp_PNC/deutschpath` and adapts it to a shared Pi:

- **One address.** The frontend is built with `NEXT_PUBLIC_API_URL=/dpapi`; `serve.py` sends `/dpapi/…` to the
  backend and everything else to the frontend.
- **🍍 Hub bar.** A page opened in the browser comes in a frame under a slim top bar with 🍍 Hub, like Game-Anything;
  the address bar follows the page shown in the frame. The hub's floating button is off.
- **One profile per person.** The frontend is built with `NEXT_PUBLIC_USER_ID=__HUBUSER__`; `serve.py` replaces that
  word, in what the browser sends, with `hub-<Telegram ID>` (the hub's `X-Hub-User`), so each person has their own
  books, words, progress and level.
- **Always on.** DeutschPath stops its servers when a tab closes (`ShutdownGuard`) or with its "Turn off" button.
  The install script takes both out of the frontend, and `serve.py` answers `/shutdown` itself without forwarding it.
- **Settings are the Admin's.** Only the Admin may change the Gemini key or import/export the database
  (`/dpapi/settings/…`); other people get 403.
- With `HUB_SECRET` in `~/Webapp_PNC/deutschpath/.env` (the hub writes it), only requests coming through the hub are answered.

Data: `~/Webapp_PNC/deutschpath/backend/deutschpath.db` (SQLite) and `~/Webapp_PNC/deutschpath/backend/uploads/` (books). The Gemini key is
in `~/Webapp_PNC/deutschpath/backend/.env`.

## Gemini key

Get a free key at <https://aistudio.google.com/apikey> and paste it, as the Admin, in DeutschPath → **Settings**.
The free tier covers text (about 250 requests a day for Gemini 2.5 Flash). The voice (TTS) model has no free tier:
keep voice auto-play off to stay free. Everyone using DeutschPath shares this key and its limits.

## Install or update

```bash
cd ~/Webapp_PNC/mini-pineapple && git pull && bash deploy/deutschpath/install.sh
```

Needs Node.js 20 or newer and about 1.5 GB of disk. The frontend is built on the Pi, only when DeutschPath has a new
version (a few minutes). The script restarts the hub, which adds DeutschPath to the Knowledge folder (for the Admin).
Give other people access in Admin → Access.

## Remove

```bash
systemctl --user disable --now deutschpath deutschpath-api deutschpath-web
rm ~/.config/systemd/user/deutschpath*.service && systemctl --user daemon-reload
rm -rf ~/Webapp_PNC/deutschpath
```

and delete the app in Admin → Apps & bots.
