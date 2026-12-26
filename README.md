# Push-to-talk mic

A small ESP32-S3 device that types what you say into any window on your PC.

- **Hold the button and talk.** Release it, and your words are typed where your cursor is.
- **Press the button twice quickly** to press Enter.

Speech becomes text on your own PC with [Whisper](https://github.com/ggml-org/whisper.cpp). It is free, has no word limit, and your voice is never saved or sent to the internet. English and Hindi work today.

![Circuit diagram](wiring/circuit-diagram.png)

## Parts

| Part | Job |
|---|---|
| ESP32-S3 N16R8 board | The brain, with a built-in RGB LED |
| INMP441 | Microphone |
| Push button | Talk, and Enter |
| 18650 cell and holder | Battery |
| HW-373 (TP4056) | Charges the battery by USB-C |
| MT3608 | Makes 5.0 V from the battery |
| Slide switch, two 150 kOhm resistors | Power switch, battery level |

Open [wiring/index.html](wiring/index.html) in a browser for every wire, step by step. Two rules matter most:

- Set the MT3608 to **5.0 V before** you connect it to the board.
- Turn the slide switch **off** before you plug in USB.

## 1. Load the firmware

Install [Arduino IDE 2](https://www.arduino.cc/en/software) with the **esp32** boards package by Espressif (tested with 3.3.8). Plug in the board, then run:

```powershell
powershell -ExecutionPolicy Bypass -File firmware\mic.ps1
```

It builds and loads the firmware, then tests the mic and button. The LED blinks yellow if the mic gives no data, and is dim green when the mic is OK. Press Ctrl+C when you are done.

This test saves your recordings in `firmware/recordings`. The app below never does.

## 2. Start the app

You need Windows, [Python 3](https://www.python.org/downloads/), and an [ffmpeg](https://ffmpeg.org/download.html) that has Whisper built in. The "full" build from gyan.dev has it.

Download [ggml-large-v3-turbo-q5_0.bin](https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-large-v3-turbo-q5_0.bin) (547 MB) into `app/models`, then run:

```powershell
python app\push_to_talk.py
```

Add `en`, `hi` or `gu` at the end to fix the language. English only is about 0.3 seconds faster.

Text is ready about 1 second after you release the button (measured on an NVIDIA RTX 3050). The app uses about 0.8 GB of graphics memory.

## Status

| Feature | State |
|---|---|
| USB cable | Works |
| Bluetooth | In progress |
| Running from the battery | Not tested yet |
| Gujarati to English | Planned |
