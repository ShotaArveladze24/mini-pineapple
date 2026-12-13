# 📝 Note_Taker (EdgeEver)

**📝 Note_Taker**, in the hub's **📚 Knowledge** folder, is [EdgeEver](https://github.com/tianma-if/edgeever)
(AGPL-3.0), an open-source notes and knowledge-base app in the style of Evernote: notebooks in a tree, tags, a
rich-text / Markdown editor, tables, whiteboards, mind maps and diagrams, full-text search, revision history,
import from Evernote, Obsidian, Notion and others, and export to Markdown, HTML, PDF and images. It runs unchanged
from the project's official Docker image.

## Logging in

EdgeEver keeps its own accounts, separate from the hub. The first time, log in with the user **admin** and the
password the installer generated. See it on the Pi with:

```
grep ^EDGE_EVER_AUTH_PASSWORD= ~/Webapp_PNC/edgeever/.env
```

The login lasts 400 days on each device. To let other people write their own notes, tick 📝 Note_Taker for them
in Admin → Access and create an account for each of them in EdgeEver (its settings, as admin): everyone with hub
access reaches the EdgeEver login page, but only EdgeEver accounts can open notes.

Good to know:

- the 🍍 Hub button (bottom left) goes back to the apps page;
- EdgeEver's own phone and desktop apps and the web-clipper extension can connect to it only if they can reach
  it directly; through the hub only the web page works;
- public share links and forms need the hub login too (only people with hub access can open them);
- AI features need your own API key (EdgeEver settings); without one they are simply not used;
- EdgeEver wants to install a service worker (offline copies) for the whole address; the hub stops it, because
  all the apps share that address (see PLATFORM.md). EdgeEver works normally online.

## Install and update (on the Pi)

```
cd ~/Webapp_PNC/mini-pineapple && git pull && bash deploy/edgeever/install.sh
```

No sudo needed (the Pi user must be in the docker group, as for World Monitor). The script:

- keeps its settings in `~/Webapp_PNC/edgeever/.env` (private): the admin user and its generated password, and the EdgeEver
  version, set to the newest release each time the script runs (so re-running it updates EdgeEver);
- pulls the image `ghcr.io/tianma-if/edgeever` and starts it with `deploy/edgeever/compose.yaml`: open on
  127.0.0.1:8012 only, memory capped at 1 GB, no extra privileges;
- installs the user service `edgeever` and restarts the hub, which adds 📝 Note_Taker to 📚 Knowledge.

| What | Where |
|---|---|
| Notes database, pictures, attachments | `~/Webapp_PNC/edgeever/data` (back it up by copying it; EdgeEver also exports ZIPs) |
| Settings and password | `~/Webapp_PNC/edgeever/.env` |
| Logs | `docker logs --tail 50 edgeever` |
