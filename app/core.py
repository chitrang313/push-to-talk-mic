"""Everything except the window: finds the mic, listens, converts and types.

It reports what happens by calling tell(event, value):

connection  "Bluetooth", "USB", "searching", "no bluetooth", "bluetooth stuck", "restarting",
            "other mic", "usb busy"
activity    "starting", "ready", "listening", "converting", "typed", "enter", "nothing", "approve"
level       0 to 1, how loud you talk
status      (mic, battery volts)
text        (what you said, seconds it took)
problem     (what is wrong, how to fix it)
download    0 to 1, only at the very first start
"""

import logging
import queue
import threading
import time
from concurrent.futures import Future, wait

import devices
import speech
from devices import BluetoothDevice, Busy, Lost, NoAnswer, NoBluetooth, OtherMic, UsbDevice, usb_ports
from keyboard import SAVED, press_enter, type_text
from link import Link
from problem import Problem
from secret import load_key

log = logging.getLogger(__name__)

HELLO_SECONDS = 2  # the mic stops sending to an app that is silent for 8 seconds
SILENT_SECONDS = 12  # the mic says something every 5 seconds
NOT_OURS_SECONDS = 4  # another ESP32 board does not answer like the mic
RETRY_SECONDS = 15
LOOK_SECONDS = 0.4  # how often it looks for a USB cable


class Core:
    def __init__(self, settings, tell):
        self.settings, self.tell = settings, tell
        self.jobs = queue.Queue()
        self.running = True
        self.device = None
        self.engine = None
        self.in_front = False  # the app window itself has the cursor
        self.no_answers = 0  # Bluetooth saw the mic but could not connect, this many times in a row
        self.no_bluetooth = False
        self.restarting = False  # Bluetooth is being switched off and on
        self.search = None  # the search by Bluetooth that is going on
        self.air = threading.Lock()
        self.not_ours = {}  # USB ports and Bluetooth addresses of other boards, and until when to leave them alone
        self.key = load_key(settings.path.with_name("app.key"))

    def start(self):
        threading.Thread(target=self._work, name="speech", daemon=True).start()
        threading.Thread(target=self._connect, name="mic", daemon=True).start()

    def stop(self):
        self.running = False
        if self.device:
            self.device.close()
        if self.engine:
            self.engine.stop()

    def reconnect(self):
        """Look for the mic again, after a change in the settings."""
        self.not_ours.clear()
        self.search, self.no_answers, self.no_bluetooth = None, 0, False
        if self.device:
            self.device.close()

    def forget_mic(self):
        """The next mic that is found may be a new one."""
        self.settings["mic"] = ""
        self.reconnect()

    def restart_bluetooth(self):
        """Only when the user asks for it: it disconnects all Bluetooth devices for a moment."""
        if self.restarting:
            return
        self.restarting, self.search, self.no_answers = True, None, 0
        self.tell("connection", "restarting")
        threading.Thread(target=self._restart_bluetooth, name="restart", daemon=True).start()

    def _restart_bluetooth(self):
        try:
            devices.restart_bluetooth()
        except Exception as error:
            log.warning("restart: %r", error)
        self.restarting = False

    # ---------- The mic ----------
    def _connect(self):
        while self.running:
            self.device = self._find()
            if not self.device:
                continue
            try:
                self._listen(self.device)
            except Lost as error:
                log.info("lost: %s", error)
            except Exception:  # whatever happens, look for the mic again
                log.exception("listening failed")
            finally:
                self.device.close()
                self.device = None
        log.info("stopped")

    def _find(self):
        """One quick look at USB, while Bluetooth searches on the side. So a cable is seen at once."""
        way = self.settings["connect"]
        usb_busy = False
        if way != "bluetooth":
            for port in usb_ports():
                if port in self._others():
                    continue
                try:
                    return UsbDevice(port, self.key)
                except Busy:
                    usb_busy = True
                except Lost as error:
                    log.info("%s: %s", port, error)
        if way != "usb" and not self.restarting and (device := self._search()):
            return device
        if self.restarting:
            state = "restarting"
        elif usb_busy:
            state = "usb busy"
        elif self.no_bluetooth:
            state = "no bluetooth"
        elif self.no_answers > 1:
            state = "bluetooth stuck"
        elif any(":" in name or "-" in name for name in self._others()):
            state = "other mic"
        else:
            state = "searching"
        self.tell("connection", state)
        if way == "usb" or self.restarting or not self.search:
            time.sleep(LOOK_SECONDS)
        return None

    def _search(self):
        """Gives the mic if Bluetooth has found it by now."""
        if not self.search:
            self.search = Future()
            threading.Thread(target=self._search_air, args=(self.search,), name="search", daemon=True).start()
        search = self.search
        wait([search], LOOK_SECONDS)
        if not search.done():
            return None
        self.search = None
        self.no_bluetooth = False
        try:
            device = search.result()
            self.settings["mic"] = device.key.hex()
            self.no_answers = 0
            return device
        except NoAnswer as error:
            log.info("bluetooth, no answer: %s", error)
            self.no_answers += 1
        except NoBluetooth:
            self.no_bluetooth = True
        except OtherMic as error:
            log.info("another mic at %s", error)
            self.not_ours[str(error)] = time.monotonic() + 60
        except Lost as error:
            log.info("bluetooth: %s", error)
        return None

    def _search_air(self, search):
        with self.air:  # two connections at once would disturb each other
            try:
                device = BluetoothDevice(self.key, bytes.fromhex(self.settings["mic"]), self._others())
            except Exception as error:
                search.set_exception(error)
                return
            if search is not self.search or self.device:  # too late, there is a cable now
                device.close()
                search.set_exception(Lost("not needed any more"))
            else:
                search.set_result(device)

    def _others(self):
        now = time.monotonic()
        return [name for name, until in self.not_ours.items() if until > now]

    def _listen(self, device):
        link = Link()
        known = False  # it has answered like our mic
        began = heard = said = time.monotonic()
        while self.running:
            now = time.monotonic()
            if now - said >= HELLO_SECONDS:
                device.hello()
                said = now
            data = device.read()
            if data:
                heard = now
            elif now - heard > SILENT_SECONDS:
                raise Lost("silent")
            for event, value in link.feed(data):
                if not known:
                    known = True
                    self.tell("connection", device.kind)
                self._heard(event, value)
            if not known and now - began > NOT_OURS_SECONDS and device.kind == "USB":
                self.not_ours[device.name] = now + 60
                raise Lost("not the mic")

    def _heard(self, event, value):
        if event == "piece":
            self.tell("level", max(0.0, min(1.0, (max(speech.loudness(value)) + 50) / 40)))
        elif event == "start":
            self.tell("activity", "listening")
        elif event == "sound":
            self.jobs.put(("sound", value))
        elif event == "enter":
            self.jobs.put(("enter", None))
        elif event == "approve":
            self.tell("activity", "approve")
        elif event == "status":
            self.tell("status", value)
        elif event == "mic":  # it came by cable, so it is yours. Bluetooth will know it from now on
            self.settings["mic"] = value
        elif event == "damaged":
            self.tell("problem", ("The recording did not arrive complete", "Please say it again."))

    # ---------- Speech to text ----------
    def _work(self):
        """Handles recordings and Enter one by one, in the order they happened."""
        while self.running and not self.engine:
            self.tell("activity", "starting")
            try:
                model = speech.find_model() or speech.download_model(lambda part: self.tell("download", part))
                self.tell("activity", "starting")
                self.engine = speech.start_whisper(model, self.settings["language"])
            except Problem as error:
                self.tell("problem", (error.title, error.fix))
                time.sleep(RETRY_SECONDS)
        self.tell("activity", "ready")
        while True:
            job, sound = self.jobs.get()
            try:
                self._press_enter() if job == "enter" else self._convert(sound)
            except Problem as error:
                self.tell("problem", (error.title, error.fix))
            except Exception as error:  # one bad recording must not stop the app
                log.exception("job failed")
                self.tell("problem", ("That recording did not work", f"{type(error).__name__}. Please say it again."))

    def _press_enter(self):
        press_enter()
        self.tell("activity", "enter")

    def _convert(self, sound):
        start = time.perf_counter()
        if not speech.has_speech(sound):
            self.tell("activity", "nothing")
            return
        self.tell("activity", "converting")
        text = speech.speech_only(self.engine.text(sound, self.settings["language"]))
        if not text:
            self.tell("activity", "nothing")
            return
        self.tell("text", (text, time.perf_counter() - start))
        if self.in_front:
            raise Problem("Click where the text should go", "This app was in front. " + SAVED)
        type_text(text + " ")
        self.tell("activity", "typed")
