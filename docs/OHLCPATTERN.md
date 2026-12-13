# OHLC Patterns behind Pineapple Hub

**🕯 OHLC Patterns** (in the **📚 Knowledge** folder) comes from our fork
[ShotaArveladze24/ohlcpattern](https://github.com/ShotaArveladze24/ohlcpattern) of
[tempusoneps/ohlcpattern](https://github.com/tempusoneps/ohlcpattern) (MIT), a Python library that finds candlestick
patterns (engulfing, harami, morning star, gaps, necks, three methods, fair value gaps…) in OHLC price data. The fork
adds a web app in `webapp/`:

- **📈 Analyze**: search a ticker on Yahoo Finance (stocks, ETFs, indices, crypto, forex, futures), choose the period
  and the interval (1 day … 5 minutes; Yahoo keeps 5–30 minute candles for 60 days and hourly ones for 2 years), and
  get a candlestick chart (drag, zoom) with ▲ bullish / ▼ bearish / ● neutral marks, chips to hide pattern types, the
  list of candles with a pattern, and CSV downloads of the **whole price series** and of the patterns. The bundled
  sample and CSV uploads (Open, High, Low, Close; up to 8 MB) still work.
- **⭐ Watchlists**: folders of tickers, one per instrument type (📈 stocks, 🧺 ETFs, 🪙 crypto, 💱 forex, 📊 indices,
  ⛽ futures, 🏦 funds, 📜 bonds) or per 💼 portfolio, with the last close and the day's change. Add tickers from the
  search, move them between folders, remove them; rename and delete folders; ⬇ 5 years of daily prices per ticker.
  Each hub person has their own watchlists.
- **📚 Guide**: the library's cheat-sheet pictures.

```
hub 127.0.0.1:8100 ──▶ ~/Webapp_PNC/ohlcpattern/webapp/serve.py 127.0.0.1:8006 ──▶ Yahoo Finance (yfinance)
                       ~/Webapp_PNC/ohlcpattern/.venv (pandas, yfinance) · ~/Webapp_PNC/ohlcpattern/data/webapp.db (watchlists)
```

- `deploy/ohlcpattern/install.sh` clones the fork into `~/Webapp_PNC/ohlcpattern` (an install from the original repository is
  switched to the fork in place), installs `webapp/requirements.txt` in `~/Webapp_PNC/ohlcpattern/.venv` and the user service
  `ohlcpattern`, which runs `webapp/serve.py`.
- Every page has a top bar with **🍍 Hub** (back to the apps page), so the hub's floating button is off.
- With `HUB_SECRET` in `~/Webapp_PNC/ohlcpattern/.env` (the hub writes it), only requests coming through the hub are answered,
  and the watchlists belong to the hub person (`X-Hub-User`).
- Yahoo Finance answers plain scripts with "429 Too Many Requests"; yfinance imitates a browser, which works from the
  Pi. Searches are cached 10 minutes, series 5 minutes and quotes 1 minute, and only one call to Yahoo runs at a time.
  Prices are delayed and for personal use (Yahoo's terms).
- 2000 candles are analysed in about 3 seconds on the Pi.

## Install or update

```bash
cd ~/Webapp_PNC/mini-pineapple && git pull && bash deploy/ohlcpattern/install.sh
```

The web app's code is in the fork: change it there, push, and run the same command on the Pi. Give other people access
in Admin → Access. Back up the watchlists with `~/Webapp_PNC/ohlcpattern/data/webapp.db`.

## Remove

```bash
systemctl --user disable --now ohlcpattern
rm ~/.config/systemd/user/ohlcpattern.service && systemctl --user daemon-reload
rm -rf ~/Webapp_PNC/ohlcpattern
```

and delete the app in Admin → Apps & bots.
