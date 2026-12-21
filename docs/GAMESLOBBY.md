# 🎲 GamesLobby

[zDarius21/GamesLobby](https://github.com/zDarius21/GamesLobby) (MIT) in the hub's **📁 Other** folder. It is a phone
app (Android/iOS, made with Expo); the Pi builds its **web version** and the hub opens it like the other apps.

## Using it

The lobby groups the games:

- **Rompicapo**: Sudoku, Campo minato, Indovina la bandiera / la nazione / la parola / l'angolo, Pixel Lettere;
- **Velocità**: Reflex tester. **Strategia**: Scacchi, Dama;
- **Solitari**: piramide, FreeCell, solitario italiano, piramide italiana;
- **Carte italiane**: Briscola, 151, Scopa, Scopa accusa, Scopone scientifico, Tresette, Tresette a perdere;
- **Carte francesi**: Scala 40, Burraco, Texas Hold'em, Blackjack. **Altri**: UNO.

Every game is played against the computer (Facile, Medio, Difficile). The 🍍 button at the top of the lobby goes back
to the hub's apps page (it is not shown inside the games, where it would cover the cards; use ← to get back to the
lobby first). Statistics, games in progress and preferences are kept in the browser, per phone or PC.

Not available in the web version (they need the app's own online server, Supabase, which is not set up here):
playing online with friends, chat, friends, accounts and leaderboards: the app runs in its **guest mode**. Push
notifications and the Android updates exist only in the phone app.

## Install and update (on the Pi)

With the auto-update ([AUTOUPDATE.md](AUTOUPDATE.md)) it is installed by itself, once (task
`2026-12-21-install-gameslobby`; the first build takes several minutes). By hand:

```
cd ~/Webapp_PNC/mini-pineapple && git pull && bash deploy/gameslobby/install.sh
```

No sudo; Node.js 20 or newer is needed (already there for YT Audio). The script:

1. downloads the app into `~/Webapp_PNC/gameslobby/app` and installs its packages with npm, **without running their
   install scripts**, plus Expo's web packages (react-native-web, react-dom, @expo/metro-runtime) at the versions
   its Expo release names;
2. downloads the Piacentine cards (the app's own script: they are not in its repository);
3. adds `deploy/gameslobby/web/`: the app's Metro config plus a web stand-in for push notifications (the only phone
   module that stops the web version), and builds the web pages (`expo export --platform web`) into
   `~/Webapp_PNC/gameslobby/site` (~17 MB). The previous site stays until the new one is ready. The build's output
   is in `~/Webapp_PNC/gameslobby/build.log`;
4. deletes the packages again (~0.9 GB, only needed to build; `GL_KEEP_MODULES=1` keeps them);
5. lets the hub register the app (shared secret in `~/Webapp_PNC/gameslobby/.env`) and installs the user service
   `gameslobby`: `deploy/gameslobby/serve.py`, Python standard library, 127.0.0.1:8016, only to the hub.

Give other people access in Admin → Access. Re-run the same command to update to the app's latest version: the app's
own files are never changed (the build's additions are dropped and made again).

Logs: `journalctl --user -u gameslobby -n 50`.

## Tests

`python3 deploy/gameslobby/tests/test_gameslobby.py` (the server: hub secret, files only inside `site/`, app pages,
the 🍍 button).
