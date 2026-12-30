# 🎙️ Podcasts

Podcasts and YouTube videos (as audio) in one player, in 🧰 Tools. The Pi looks for new episodes every morning,
downloads the newest, and you listen in the browser or save the file on the phone.

## Using it

- **🏠 Home**: what you were listening to, your podcasts, the latest episodes.
- **🔍 Search**: words search your episodes and Apple's public podcast directory; **＋ Add** adds one. Or paste a link: a
  podcast's site or feed, an Apple Podcasts or Spreaker page, a YouTube channel, playlist or video.
  Spotify links do not work (Spotify gives no files): search the podcast by name instead.
- **📚 Library**: ♥ favourites, ⬇ downloaded, playlists (mixing any source), and the sources.
- **The player**: −15/+30 seconds, speed, sleep timer, next in the list, lock-screen controls. It remembers where you
  stopped, for each person.
- **⋯** on an episode: download to the Raspberry, **save on the phone** (an ordinary MP3 or M4A file), play next, add to
  a playlist, move it in the playlist, mark as played.

Podcasts also play without downloading them, straight from the publisher. YouTube has to be downloaded first: tap play
and it starts when ready.

**Who sees what:**

| | Who sees it | Who removes it |
|---|---|---|
| Podcasts (feeds, sites) and their files | everybody | who added it, the Admin |
| YouTube channels, playlists and videos | who added them, and the Admin | who added them, the Admin |
| Playlists made in the app | who made them; the Admin can open and play them | who made them |
| Favourites, listening positions | only the person | only the person |

The Admin sees 👤 and the name next to other people's things. When two people add the same YouTube channel or video the
Pi keeps one copy; each sees it as their own, and it is deleted when the last of them removes it.

The first source is [barberopodcast.it](https://www.barberopodcast.it/).

## The daily check (06:00)

At the time set in ⚙️ (later, if the Pi was off) the app reads each source and downloads the newest episodes: 3 by
default, 0 to 20 per source. Older files it downloaded by itself are deleted, unless they are a favourite, in a playlist
or half listened. A file you delete by hand does not come back. It stops downloading when less than 2 GB are free.

**No AI is needed for this.** Podcasts publish a feed (RSS), a list of episodes with the audio addresses made for
players, and YouTube channels are read with yt-dlp: quick, exact, and without using up a Claude plan.

### Claude, for sites without a feed

When a site has neither a feed nor audio links, the app needs someone to read it. There are two ways, with the same
request and the same JSON (`podcast-episodes/1`, [request](../podcasts/import/PROMPT.md),
[template](../podcasts/import/template.json)):

1. **Claude Code on the Raspberry**: the daily check runs it by itself, only when such a source exists. If it finds the
   feed, that source needs no Claude from then on.
2. **By hand**: ⚙️ → *Copy the request for Claude*, then paste the answer there.

To set up the first way, on the Pi (64-bit system, 4 GB of memory or more, a Claude paid plan):

```bash
curl -fsSL https://claude.ai/install.sh | bash
claude            # sign in once, then /exit
```

⚙️ then says "Claude Code is ready". Instead of signing in there, `claude setup-token` gives a token valid one year:
put it in `~/Webapp_PNC/podcast-player/.env` as `CLAUDE_CODE_OAUTH_TOKEN=…`. These runs count towards the plan's usage
limits. Claude gets no access to files or commands: only web search, and opening those sites and a few podcast hosts.

## Install, update

`bash deploy/podcasts/install.sh` (the auto-update does it). User service `podcast-player` on 127.0.0.1:8022, only
through the hub. Data in `~/Webapp_PNC/podcast-player`: `podcasts.db` and `library/`. YouTube uses the yt-dlp of
🎧 YT Audio, updated weekly.

Tests: `python3 podcasts/tests/test_podcasts.py` (local servers, no internet).
Problems: `journalctl --user -u podcast-player -n 50`.

The app connects only to public internet addresses, so a link cannot make it read the home network. Download only what
you may keep: for personal listening, respecting the terms of the sites (YouTube's do not allow downloads in general).
