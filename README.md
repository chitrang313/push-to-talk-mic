# Push-to-talk mic

A small wireless mic with one button. Hold the button and talk, and your words are typed where your cursor is: in Claude, in any other AI chat, in any window.

![The app: ready, listening, and typed](docs/app.png)

- **Hold the button** and talk, up to 30 seconds. Let go, and the text is typed.
- **Short presses:** once for a new line, twice for Enter, 3 times for a bullet point. Or say "new line" or "bullet point" while you talk.
- **English and Hindi.** The app finds out by itself which one you speak.
- **Free and private.** Your voice becomes text on your own computer. There is no account and no word limit.

Everything is on this page. To build the mic yourself, see [Make the mic](docs/make-the-mic.md). To change the app, see [Change the app](docs/change-the-app.md).

## 1. Install the app

Get the newest app from the **[download page](https://github.com/chitrang313/push-to-talk-mic/releases/latest)**.

| Computer | File | Needs |
|---|---|---|
| Windows | `Push-to-talk-mic-Windows.exe` | Windows 10 (2004) or 11, 64-bit |
| Mac | `Push-to-talk-mic-Mac.dmg` | macOS 13 or newer, Apple M1 or newer |

Keep about 1 GB of disk space free, or 2 GB for the large speech model. A graphics card is not needed, but it makes the text come much faster.

### Windows

1. Open `Push-to-talk-mic-Windows.exe`.
2. Windows may say **Windows protected your PC**, because the app has no paid certificate. Click **More info**, then **Run anyway**.
3. Click through the installer. It does not need an administrator.

### Mac

1. Open `Push-to-talk-mic-Mac.dmg` and drag the app onto **Applications**.
2. Open the app. macOS blocks it the first time, because it has no paid certificate. Click **Done**.
3. Open **System Settings > Privacy & Security**, scroll down, and click **Open Anyway**.
4. Allow **Bluetooth** when macOS asks.
5. Allow **Accessibility** when macOS asks. Without it, the app may not type for you.

After you install a newer version, macOS can forget the Accessibility permission. Remove the app from that list with the minus button, then add it again.

### The first start

<img src="docs/first-start.png" alt="The first start: the speech model is being downloaded" width="430">

The app downloads the speech model once (547 MB). [Two others](#choose-a-speech-model) are there for smaller and stronger computers. If the internet drops, it carries on from the same place. After that, the app works without internet.

- **Not now?** Click **Cancel**. What has arrived is kept, and nothing is downloaded until you click **Download**. Then it carries on from there.
- **A new version of the app** uses the model you have. It is not downloaded again.
- **You have the file already?** The app looks for the file of the model (such as `ggml-large-v3-turbo-q5_0.bin`) in its own folder, among the models of Hugging Face, and on Windows also in **Downloads**. It checks the file and uses it.

## 2. Connect the mic

You do not need to add the mic in the Bluetooth settings of your computer. The app finds it.

**With the USB cable (the easiest start)**

1. Turn the slide switch on the mic **off**.
2. Plug the cable into the mic and the computer.
3. The app shows **Connected by USB cable**.

From then on, this computer and this mic also know each other by Bluetooth.

**With Bluetooth only**

1. Switch the mic on. Its light turns dim blue.
2. Open the app. The mic starts to blink blue, and the app says **Press the button on your mic**.
3. Press the button once. That allows this computer. Nobody else can use your mic without pressing its button.

Later the app connects by itself whenever the mic is on. The mic remembers the last 4 computers, and talks to one at a time. A computer on the cable goes first. If a computer has no Bluetooth, the app asks for the USB cable.

## 3. Talk

1. Click where you want the text, for example in the message box of Claude.
2. Hold the button. Wait for the red light, then talk.
3. Let go. A moment later the text is typed.
4. Press the button twice quickly to send it with Enter.

| Button on the mic | What it does |
|---|---|
| Hold | Talk |
| 1 short press | New line, in the same message |
| 2 short presses | Enter. In a chat, that sends the message |
| 3 short presses | Bullet point |

**You can also say it.** "Shopping list bullet point milk bullet point eggs" becomes a list with two points. "New line" and "new paragraph" work the same way. In a normal sentence, such as "the new line of products", the words stay as they are.

A new line is Shift+Enter. Most chats and text programs then go on in the same message. In a table such as Excel, Shift+Enter goes to the cell above.

The short presses for a new line and a bullet point need the newest [firmware](docs/make-the-mic.md#load-the-firmware) on the mic. Saying them always works.

The app window can stay behind other windows, or be minimised. It also keeps your last 50 texts under **What you said**. There you can copy one text or all of them, or click **Clear**. **Undo** brings them back for 8 seconds. They are gone when you close the app.

On Windows, a small sign at the bottom of the screen shows that the mic hears you, also when the app window is hidden. Clicks go through it.

## What the app shows

The top of the window tells you from far away how it is. It has your colour while all is well, it is **red** while the mic hears you, and **yellow** when something needs you.

| App | Meaning | What to do |
|---|---|---|
| **Looking for your mic** | It is not connected | Press its button, switch it on, or plug in the cable |
| **Your mic is asleep** | Nobody used it for a while, so it saves its battery | Press its button, and wait a few seconds |
| **Bluetooth does not answer** | The Bluetooth of this computer is stuck | Click **Restart Bluetooth**, or use the cable |
| **Plug in the USB cable** | This computer has no Bluetooth, or it is off | Use the cable, or switch Bluetooth on |
| **Press the button on your mic** | This computer is new for the mic | Press the button once |
| **Downloading the speech model** | At the first start | Wait, or click **Cancel** |
| **Speech model missing** | You cancelled the download | Click **Download** to carry on |
| **Getting ready** | The speech model is loading | Wait a few seconds |
| **Ready** | All is well | Hold the button and talk |
| **Listening** | It hears you. The ring grows with your voice | Let go when you finish |
| **Converting** | Your voice becomes text | Wait a moment |
| **Typed** | Done, with the time it took | |
| **New line**, **Enter pressed**, **Bullet point** | You pressed the button once, twice or 3 times | |
| **No speech heard** | It was silent, or only noise | Hold the mic closer |
| **No signal from the microphone** | A mic wire is loose | See [Make the mic](docs/make-the-mic.md) |

Above that you see how the mic is connected, and how full its battery is.

| Light on the mic | Meaning |
|---|---|
| Red, green, blue, then one more colour | It starts. The last colour is the battery: green is high, yellow is medium, red is low, purple is USB power |
| Dim blue | On, but no app is connected |
| Blinking blue | A new computer wants to use it. Press the button to allow that |
| Dim green | Ready |
| Red | It is listening |
| 2 green blinks | Your voice was sent |
| 2 yellow blinks | Sent, but you were too loud or too quiet |
| 4 red blinks | No computer got it |
| 1, 2 or 3 blue blinks | New line, Enter, or bullet point |
| Slow yellow blinks | The microphone inside has a problem |

## Settings

**Language you speak** is at the bottom of the app window. Automatic hears if it is English or Hindi. If one short sentence is not clear, it takes the language of the last one. Choose English or Hindi if you always speak the same one. Then the app never guesses wrong.

**Settings**, beside it, opens a page with the rest.

**Text**

- **Speech model:** see below.
- **Write in:** choose English to speak Hindi and get English text. Only the Large speech model can do that.
- **Your words:** names and special words that the app should know, such as `Claude, GitHub, Ahmedabad`. They help in English sentences. The app does not use them for Hindi, or if you talk for less than about 2 seconds, because there they cause mistakes.
- **Understand "new line" and "bullet point":** switch it off if you want these words written down.
- **Press Enter after every text:** sends a chat message at once.

**Button** shows what the short presses do.

**App**

- **Colour:** blue, plum, green or dark.
- **Connect by:** Automatic takes the cable if it is plugged in, and Bluetooth if not. **Use a new mic** forgets the old mic and connects to another one.
- **Show a small sign over other windows** (Windows)
- **Keep running when I close the window** (Windows): the app stays near the clock. Click its icon to open it, or right-click it and choose **Quit**.
- **Open when the computer starts:** the app then starts minimised.

### Choose a speech model

<img src="docs/speech-models.png" alt="The page with the three speech models" width="451">

Click **Settings**, then **Speech model**. The app marks the one that suits your computer.

| | Small | Medium | Large |
|---|---|---|---|
| Download | 181 MB | 547 MB | 1031 MB |
| Graphics memory it uses | 0.4 GB | 0.8 GB | 1.6 GB |
| Time for a sentence, with a graphics card (RTX 3050) | 0.13 s | 0.35 s | 0.54 s |
| Time for a sentence, without one (Ryzen 5 3600) | 2.5 s | 11.6 s | not measured |
| Wrong English words, quiet room | 4 of 146 | 1 of 146 | 0 of 146 |
| Wrong English words, quiet voice in noise | 24 of 146 | 10 of 146 | 7 of 146 |
| Hindi (our estimate, not measured yet) | weak | good | best |
| Writes English when you speak Hindi | no | no | yes |

The English words were spoken by two computer voices with an Indian accent. Your own voice can give other numbers.

- You can go on talking with the old model while a new one is downloaded. **Cancel** keeps the old one.
- If a model does not work on your computer, the app goes back to the one before.
- Every model you downloaded stays on your disk, so you can switch back at once. To free the space, delete its `ggml-….bin` file in the [app's folder](#fix-a-problem).

## Battery

- **Charge** with a USB-C charger in the blue charging board (HW-373), with the slide switch off.
- **Never** leave the slide switch on while a USB cable is in the mic.
- **It goes to sleep by itself** on the battery: after 30 minutes without a press, or after 5 minutes if no app is connected. Press the button to wake it up. That press only wakes it, so wait for **Ready** before you talk.
- Asleep it still uses a little power. Switch it off for the night.
- The percentage is an estimate from the voltage, so it moves in small steps and can be some percent off. With the USB cable there is no percentage.

## Fix a problem

**The app keeps looking for the mic.** Is the slide switch on, and does the mic show dim blue? Switch it off and on. If another computer nearby has the app open, close it there: the mic talks to one computer at a time.

**"Bluetooth does not answer".** Some Bluetooth adapters get stuck, mostly older USB ones. Click **Restart Bluetooth** in the app. Your other Bluetooth devices disconnect for a few seconds too. If that does not help, take the adapter out and put it back, or use the cable.

**"This is a different mic".** The app found a mic that is not the one it knows. Plug it in by USB once, or choose **Settings > App > Connect by > Use a new mic**.

**"The USB port is busy".** Another program uses it. Close Arduino IDE or `mic.ps1`.

**The cable does nothing.** Some cables only charge. Try another cable.

**The text appears in the app, but not in my window.** Click in your window first. On Windows, a program that runs as administrator does not accept typing from normal apps. On a Mac, check the Accessibility permission. You can always click **Copy**.

**Wrong words.** Hold the mic about a hand away from your mouth. Choose your language in the settings, add names to **Your words**, or take a larger [speech model](#choose-a-speech-model).

**The text comes slowly.** Without a graphics card, the computer needs much longer: from a few seconds to half a minute on a very small one. Choose the small [speech model](#choose-a-speech-model), and say shorter parts.

**Something else.** The app keeps notes about problems, never about what you say, in `log.txt`:
Windows `%LOCALAPPDATA%\Push-to-talk mic`, Mac `~/Library/Application Support/Push-to-talk mic`.

## Your privacy

- Your voice goes from the mic to your computer, and nowhere else. Sound sent by Bluetooth is encrypted.
- The app never saves your voice. Your texts stay in memory until you close the app.
- The app uses the internet only to download the speech model.

## Remove the app

- **Windows:** Settings > Apps > Installed apps > Push-to-talk mic > Uninstall. It asks if the speech models should go too.
- **Mac:** switch off **Open at start-up**, move the app to the Trash, and delete the folder named above.

## What is tested

| Part | State |
|---|---|
| USB cable | Works, tested with the real mic on Windows 11 |
| Windows app | Every build is installed, opened and removed on a GitHub computer, and must understand a real recording. Used by a person with the real mic, in English and Hindi |
| Mac app | Every build is installed on a GitHub computer, and must understand a real recording. Not tried by a person yet |
| Bluetooth, encrypted | Works, tested with the real mic on Windows 11: connected in about 1.3 seconds. Not tried on a Mac yet |
| The three speech models, and switching between them | Works on Windows 11 with a graphics card, tested with recordings. Not tried on a Mac yet |
| "New line" and "bullet point" by voice | 55 of 56 sentences right, spoken by four computer voices. One of them read Hindi with an English accent, and was not understood |
| 1, 2 and 3 short presses | Work, tried by a person with the real button. The logic is also tested on a computer with 200,000 random presses |
| **Restart Bluetooth** button | Not tested yet |
| Running from the battery, and the percentage | Works with the real mic over Bluetooth. How long a charge lasts, and how exact the percentage is, are not measured yet. A first estimate is 9 to 12 hours of being switched on |
| Going to sleep, and waking up with the button | Works with the real mic, sent to sleep by a command. The waits of 5 and 30 minutes on the battery are not tried yet |
| Gujarati to English | Planned |

## Thanks

Speech to text is [Whisper](https://github.com/openai/whisper) by OpenAI, run by [whisper.cpp](https://github.com/ggml-org/whisper.cpp). Bluetooth in the app is [Bleak](https://github.com/hbldh/bleak).
