# Make the mic

[Back to the guide](../README.md)

## Parts

| Part | Job |
|---|---|
| ESP32-S3 N16R8 board | The brain, with Bluetooth and an RGB light |
| INMP441 | Microphone |
| Push button | Talk, and Enter |
| 18650 cell and holder | Battery |
| HW-373 (TP4056) | Charges the battery by USB-C |
| MT3608 | Makes 5.0 V from the battery |
| Slide switch | On and off |
| Two 150 kOhm resistors | Let the board measure the battery |

To try it with the USB cable first, you only need the board, the microphone and the button.

## Wires

![Circuit diagram](../wiring/circuit-diagram.png)

| From | To the board |
|---|---|
| Mic SD | 4 |
| Mic SCK | 5 |
| Mic WS | 6 |
| Mic VDD | 3V3 |
| Mic GND and L/R | GND |
| Button, two opposite corners | 7 and GND |
| Middle of the two resistors | 10 |
| MT3608 VOUT+ | 5Vin |
| MT3608 VOUT- | GND |

For every wire step by step, download this project (**Code > Download ZIP**) and open `wiring/index.html` in a browser.

**Before you connect power**

- Set the MT3608 to **5.0 V before** you connect it to the board. A higher voltage can destroy the board.
- Check your multimeter first: a new AA battery must show 1.5 to 1.6 V. A meter with a low battery of its own shows too much, and then your 5.0 V is really less.
- Turn the slide switch **off** before you plug a USB cable into the board, and before you charge.
- The mic's VDD goes to **3V3**, never to 5Vin.

## Load the firmware

1. Install [Arduino IDE 2](https://www.arduino.cc/en/software). In its Boards Manager, install **esp32** by Espressif (tested with 3.3.8).
2. Turn the slide switch off, and plug the board into a Windows PC.
3. Open PowerShell in the project folder, and run:

```powershell
powershell -ExecutionPolicy Bypass -File firmware\mic.ps1
```

It builds and loads the firmware, then checks the mic. Hold the button, talk, let go, and press it twice. When you see **ALL 4 USB TESTS PASSED**, press Ctrl+C and open the app.

This test saves your recordings in `firmware/recordings`, so you can hear how the mic sounds. The app never saves any.

On a Mac, open `firmware/push_to_talk/push_to_talk.ino` in Arduino IDE. The settings to choose are at the top of that file.

## If a check fails

| Message | Check |
|---|---|
| `MIC no data` | VDD to 3V3, GND to GND, SCK to 5, WS to 6, SD to 4 |
| `MIC the SD wire is stuck high` | SD must not touch 3V3 |
| `MIC works, but L/R is not on GND` | L/R to GND |
| `BUTTON reads pressed all the time` | Use two legs at opposite corners |
| The RGB light is fine by USB, but stays dark on the battery | The board gets too little voltage: the 5.0 V setting, your multimeter's own battery, and thin or loose power wires |
| `POWER it restarted because the voltage dropped` | The 5.0 V setting, and thin or loose power wires |
| `COM5 is used by another program` | Close the app and Arduino IDE |

If loading fails, hold **BOOT**, press and release **RST**, release **BOOT**, and run the command again.
