# ⛳ NeoTurf Scotland

A page that patches **your own** Neo Turf Masters ROMs with
[dericmiller/NeoTurfScotland](https://github.com/dericmiller/NeoTurfScotland): the Scotland course of the Neo Geo CD
version, in the MVS/AES (arcade) version, in place of the Australia course. It is in the hub's **📁 Other** folder.

It does not play the game, and it does not provide the game: you need legitimate copies of the original ROM files
and an emulator (MAME, FinalBurn Neo, …) or an Analogue Pocket / MiSTer.

## Using it

1. Choose the kind: **MAME** or **Analogue Pocket / MiSTer** (it also switches by itself to the kind your files
   belong to).
2. Choose the files: for MAME `turfmast.zip` as it is (or its 9 `200-…` files); for Pocket/MiSTer the 6 files
   `crom0`, `fpga`, `m1rom`, `prom`, `srom`, `vroma0`. Files are recognised by their SHA-1 (the values of the
   NeoTurfScotland README), not by their name; other files are ignored. A ✗ marks a file that is still missing.
3. **Apply the patch**: the page downloads the patches from the Pi, applies them, checks every result against the
   SHA-1 the README gives, and offers a zip: `turfmast.zip` (MAME) or `turfmast-scotland.zip` (Pocket/MiSTer).
4. MAME: put `turfmast.zip` in the `roms` folder (keep a copy of the original) and start it with `mame turfmast`.
   MAME warns that the ROMs are modified: expected. The Neo Geo BIOS (`neogeo.zip`) is needed as usual, unchanged.

The ROMs never leave the phone or PC: reading, patching and zipping happen in the browser (it needs HTTPS, which the
hub has). Big files: the MAME set is about 30 MB, fine on a recent phone.

## Install and update (on the Pi)

With the auto-update ([AUTOUPDATE.md](AUTOUPDATE.md)) it is installed by itself, once (task
`2026-12-20-install-neoturf`). By hand:

```
cd ~/Webapp_PNC/mini-pineapple && git pull && bash deploy/neoturf/install.sh
```

No sudo. The script downloads NeoTurfScotland into `~/Webapp_PNC/neoturf-scotland`, installs the user service
`neoturf` (`neoturf/serve.py`: Python standard library, 127.0.0.1:8016; it serves only the page and the 10 `.ips`
files) and restarts the hub, which adds ⛳ NeoTurf Scotland to 📁 Other for the Admin. Give other people access in
Admin → Access. Re-run the same command to get newer patches.

## Licence

NeoTurfScotland has no licence file, so this repository does not copy its patches: the Pi downloads them from GitHub
for personal use. The page (`neoturf/`) is ours.

## Tests

`python3 neoturf/tests/test_neoturf.py` (the server: only the page and the patches are served).
