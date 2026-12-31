# 🕢 File Watcher (automatic import of JSON files)

Every day at **07:45** (Swiss time) the Raspberry looks for the JSON files made by Claude's scheduled tasks and imports
each into its app. Importing by hand in the apps keeps working.

```
Claude's scheduled tasks ──save──▶ private repository pineapple-inbox ──07:45──▶ Raspberry ──▶ the right app
                                   files put in the folder inbox/ by hand ───────▶
```

| `format` in the file | App |
|---|---|
| `offer-scout/1` | 🏷️ Offer Scout, into the product named in the file's `product` |
| `funding-scout/1`, `funding-trends/1` | 💰 Funding Scout, calls or trends |
| `podcast-episodes/1` | 🎙️ Podcasts |

- The file's name and folder do not matter, only its `format`. Older files go first, so the newest result counts.
- **Each file is imported once.** One that you already imported by hand is recognised by its summary and left out.
- An app that does not answer, or a product that Offer Scout does not have (yet): the file waits and is tried again
  the next day. A file that is not valid is marked as not imported, with the reason.
- If the Raspberry is off at 07:45, the check runs when it is back.
- The import page of Offer Scout (open a product) and of Funding Scout shows the last check and the last three files.

The repository is private because the files say what you are looking for. The Raspberry reads it with a key of its own
that cannot write and opens nothing else.

## Set up (once)

Auto-update installs it (by hand: `bash ~/Webapp_PNC/mini-pineapple/deploy/filewatcher/install.sh`). Then:

1. Show the Raspberry's public key: `cat ~/Webapp_PNC/file-watcher/key.pub`
2. On GitHub: `pineapple-inbox` → Settings → Deploy keys → Add deploy key. Paste it and leave **Allow write access** off.

3. The scheduled tasks can only write to a repository that was added when they were created, so they are made again,
   once, in a **new chat on claude.ai**, with this message:

```
Add my private GitHub repository ShotaArveladze24/pineapple-inbox to this chat, with write access.
Then replace my three scheduled tasks "Lavatrice", "Funding Scout search" and "Trends For BDT": for each one make a new
scheduled task with that repository, the same name, the same schedule and time zone, the same model, and exactly the same
instructions, plus this paragraph at the end:

"Delivery: besides giving me the file as usual, commit the same .json file to the repository
ShotaArveladze24/pineapple-inbox and push it to its branch main (no pull request, no other branch, nothing else changed;
if the push is rejected, pull with rebase and push again). My Raspberry Pi imports it from there every day at 07:45. In
your final message say in one line whether the push worked, and if not, the exact error."

When the three new ones exist, turn the old ones off (do not delete them), so that nothing runs twice. Then run the new
"Lavatrice" once now and tell me whether its file is in the repository.
```

A new scheduled task for one of these apps needs the same: the repository, and the Delivery paragraph.

## Use

```
systemctl --user start pineapple-filewatcher                 # look now
journalctl --user -u pineapple-filewatcher -n 30             # what it did
systemctl --user list-timers pineapple-filewatcher.timer     # when it runs next
```

Files by hand: put them in `~/Webapp_PNC/file-watcher/inbox/`; they move to `done/` or `failed/` in it.

| What | Where |
|---|---|
| Code | `filewatcher/watch.py` (Python standard library), setup in `deploy/filewatcher/` |
| Data | `~/Webapp_PNC/file-watcher/`: `key`, `repo/` (copy of the repository), `inbox/`, `state.json` (files seen) |
| Another repository | `FILEWATCHER_REPO` in the environment of the service |

A new app: add its format, folder and port to `APPS`, and its import to `IMPORT`, in `watch.py`.
Tests: `python3 filewatcher/tests/test_filewatcher.py`.
