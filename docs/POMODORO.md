# 🍅 PomodoroClock

A Pomodoro timer: focused work sessions and short breaks. It is the static page of
[topinii/pomodoro-clock](https://github.com/topinii/pomodoro-clock), unchanged, in the hub's **🧰 Tools** folder.

## Using it

- **Session Length** and **Break Length** (− / +, 1 to 60 minutes; 25 and 5 by default);
- **Start / Pause** and **Reset**; the ring shows how much of the session or break has gone;
- at the end of a session it rings and switches to the break (the page turns to break colours), then back.

The settings are not saved: a reload goes back to 25 / 5. The 🍍 Hub button (bottom left) goes back to the apps page.

Good to know:

- the timer runs in the page: keep the page open and the screen on. A phone that locks the screen or puts the browser
  in the background slows or stops the countdown, and the bell may not ring;
- the bell sound and the fonts come from other websites (soundjay.com, Google Fonts); without them a short beep and
  the phone's own font are used.

## Install and update (on the Pi)

```
cd ~/Webapp_PNC/mini-pineapple && git pull && bash deploy/pomodoro/install.sh
```

No sudo needed. The script downloads the page into `~/Webapp_PNC/pomodoro-clock`, installs the user service `pomodoro`
(`deploy/pomodoro/serve.py`: Python standard library, 127.0.0.1:8011, only `index.html`, `styles.css` and
`script.js` are served) and restarts the hub, which adds 🍅 PomodoroClock to 🧰 Tools for the Admin. Give other
people access in Admin → Access. Re-run the same command to update to the latest version.

## Licence

The repository has no licence file, so this repository does not copy its files: the Pi downloads them from GitHub
for personal use. Ask the author before sharing or changing them.
