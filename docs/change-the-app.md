# Change the app

[Back to the guide](../README.md)

## New downloads, by themselves

Every change on the `main` branch that touches `app/` or `build/` starts [a build](../.github/workflows/build.yml):

1. It runs the tests on Windows and on a Mac.
2. It packs the app, installs it like you do, and lets it turn a real recording into text.
3. If all of that works on both, the new `.exe` and `.dmg` go to the [download page](https://github.com/chitrang313/push-to-talk-mic/releases). If anything fails, the last working version stays there.

To try a build without publishing it, push to a branch named `build/something`. The files are then on the page of that build, for 5 days.

Changes to the guide or the pictures start no build. In a private project, GitHub gives a limited number of free build minutes each month, and Mac minutes count about 10 times. The speech program takes 12 minutes to build, so it is kept and used again.

## Run it from source

You need Python 3.11 or newer, and an [ffmpeg](https://ffmpeg.org/download.html) with Whisper inside. The "full" build from gyan.dev has it.

```powershell
python -m venv app\.venv
```

```powershell
app\.venv\Scripts\pip install -r app\requirements.txt
```

```powershell
app\.venv\Scripts\python app\main.py
```

The tests:

```powershell
app\.venv\Scripts\python -m unittest discover -s app\tests
```

To try out a change in the speech settings, `app/tests/bench.py` measures speed and wrong words. It needs the speech program in `app/engine`.

## How it is made

| File | Job |
|---|---|
| `app/main.py` | Starts the app |
| `app/window.py`, `app/paper.py` | Draw the window, and the list of your last texts |
| `app/settings_page.py`, `app/chooser.py` | The pages with the settings and with the speech models |
| `app/page.py`, `app/pictures.py`, `app/presses.py` | Parts that all pages use, smooth round pictures, and the help for the button |
| `app/sign.py`, `app/tray.py` | The small sign over other windows, and the icon near the clock (Windows) |
| `app/style.py` | Colours and letters. To add a colour, add one line to `COLOURS` |
| `app/state.py` | Decides what the window says |
| `app/core.py` | Connects, listens, converts and types |
| `app/devices.py` | USB and Bluetooth |
| `app/secret.py` | Encrypts what goes by Bluetooth |
| `app/link.py` | Understands the mic's messages |
| `app/model.py` | The three speech models, and their download |
| `app/speech.py` | Runs Whisper |
| `app/spoken.py` | Makes new lines and bullet points when you say them |
| `app/keyboard.py` | Types the text |
| `firmware/push_to_talk/` | The program on the ESP32-S3 |
| `build/` | Makes the installer |

The mic sends your voice while you still talk, so almost nothing is left to send when you let go. By Bluetooth the sound is squeezed to a quarter of its size (IMA ADPCM), and each recording has a checksum.

The app and the mic do not use the pairing of the operating system. They agree on keys with X25519, and lock every message with AES-256-GCM. The mic only accepts apps that were allowed by its button or by its USB cable.
