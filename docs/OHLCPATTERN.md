# OHLC Patterns behind Pineapple Hub

[ohlcpattern](https://github.com/tempusoneps/ohlcpattern) (MIT licence) is a Python library that finds candlestick
patterns (engulfing, harami, morning star, gaps, necks, three methods, fair value gaps…) in OHLC price data. It has
no web page of its own, so `deploy/ohlcpattern/serve.py` gives it one. The hub opens it as **🕯 OHLC Patterns**, in
the **📁 OTHER** folder.

```
hub 127.0.0.1:8100 ──▶ serve.py 127.0.0.1:8006 ──▶ ~/ohlcpattern/src (the library) + ~/ohlcpattern/.venv (pandas)
```

- `deploy/ohlcpattern/install.sh` clones the library into `~/ohlcpattern`, next to the hub, makes a venv with pandas
  in `~/ohlcpattern/.venv` and installs the user service `ohlcpattern`.
- `serve.py` (standard library + pandas) serves:
  - `/` the page: choose the bundled sample (VN30 futures, 5-minute candles) or upload a CSV with Open, High, Low
    and Close columns (any case; a Date/Time column is optional, Binance millisecond timestamps work), the kind of
    patterns (all, reversal, continuation) and the window (last 200–3000 candles). It shows a candlestick chart
    (drag, zoom) with ▲ bullish / ▼ bearish / ● neutral marks, chips to hide pattern types, the list of candles
    with a pattern (tap one to jump to it) and a CSV download of that list;
  - `/patterns` the library's cheat-sheet pictures; `/sample.csv` an example file; `/LICENSE`.
- Every page has a top bar with **🍍 Hub** (back to the apps page), so the hub's floating button is off.
- With `HUB_SECRET` in `~/ohlcpattern/.env` (the hub writes it), only requests coming through the hub are answered.
- Uploads are limited to 8 MB and analysed in memory: nothing is kept on the Pi. One analysis runs at a time; 2000
  candles take about 10 seconds on the Pi.

## Install or update

```bash
cd ~/mini-pineapple && git pull && bash deploy/ohlcpattern/install.sh
```

It restarts the hub, which adds OHLC Patterns to the OTHER folder (for the Admin). Give other people access in
Admin → Access.

## Remove

```bash
systemctl --user disable --now ohlcpattern
rm ~/.config/systemd/user/ohlcpattern.service && systemctl --user daemon-reload
rm -rf ~/ohlcpattern
```

and delete the app in Admin → Apps & bots.
