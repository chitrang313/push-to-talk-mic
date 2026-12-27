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
no model    0 to 1: you cancelled the download, and this much of it is here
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
        self.engine = None
        self.in_front = False  # the app window itself has the cursor
        self.has_model = self.ready = False  # the speech model is here, and it is loaded
        self.may_download = threading.Event()  # not set after Cancel, also the next time the app opens
        if settings["download"]:
            self.may_download.set()
        self.renew = False  # let go of the mic and look for it again
        self.no_answers = 0  # Bluetooth saw the mic but could not connect, this many times in a row
        self.no_bluetooth = False
        self.restarting = False  # Bluetooth is being switched off and on
        self.search = None  # the search by Bluetooth that is going on
        self.guard = threading.Lock()  # for self.search
        self.air = threading.Lock()  # held while Bluetooth connects
        self.not_ours = {}  # USB ports and Bluetooth addresses of other boards, and until when to leave them alone
        self.key = load_key(settings.path.with_name("app.key"))
        self.threads = [
            threading.Thread(target=self._work, name="speech", daemon=True),
            threading.Thread(target=self._connect, name="mic", daemon=True),
        ]

    def start(self):
        for thread in self.threads:
            thread.start()

    def stop(self):
        """Leaves nothing behind: the mic is free again, and the speech program is gone."""
        self.running = False
        self.may_download.set()  # ends the waiting for your OK
        if self.engine:
            self.engine.stop()
        if self.threads[1].is_alive():
            self.threads[1].join(3)  # this thread lets go of the mic itself

    def reconnect(self):
        """Look for the mic again, after a change in the settings."""
        self.not_ours.clear()
        self.no_answers, self.no_bluetooth = 0, False
        self._forget_search()
        self.renew = True

    def forget_mic(self):
        """The next mic that is found may be a new one."""
        self.settings["mic"] = ""
        self.reconnect()

    def cancel_download(self):
        self.settings["download"] = False
        self.may_download.clear()
        self.tell("no model", speech.part_here())  # at once, even if the internet hangs just now

    def download(self):
        self.settings["download"] = True
        self.tell("download", speech.part_here())
        self.may_download.set()

    def restart_bluetooth(self):
        """Only when the user asks for it: it disconnects all Bluetooth devices for a moment."""
        if self.restarting:
            return
        self.restarting, self.no_answers = True, 0
        self._forget_search()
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
            device = None
            try:
                device = self._find()
                if device:
                    self._listen(device)
            except Lost as error:
                log.info("lost: %s", error)
            except Exception:  # whatever happens, look for the mic again
                log.exception("the mic")
                time.sleep(1)
            finally:
                if device:
                    device.close()
        self._forget_search()
        log.info("stopped")

    def _find(self):
        """One quick look at USB, while Bluetooth searches on the side. So a cable is seen at once."""
        self.renew = False  # before reading the settings, so a change right now is not missed
        way = self.settings["connect"]
        usb_busy = False
        if way != "bluetooth":
            for port in usb_ports():
                if port in self._others():
                    continue
                try:
                    device = UsbDevice(port, self.key)
                    self._forget_search()
                    return device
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
        with self.guard:
            search = self.search
            if not search:
                search = self.search = Future()
                threading.Thread(target=self._search_air, args=(search,), name="search", daemon=True).start()
        wait([search], LOOK_SECONDS)
        with self.guard:
            if search is not self.search or not search.done():
                return None
            self.search = None
        self.no_bluetooth = False
        try:
            device = search.result()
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
            self.no_answers = 0  # it did not even see the mic, so that is not a fault of Bluetooth
        return None

    def _search_air(self, search):
        with self.air:  # two connections at once would disturb each other
            if search is not self.search:
                return
            try:
                device = BluetoothDevice(self.key, bytes.fromhex(self.settings["mic"]), self._others())
            except Exception as error:
                search.set_exception(error)
                return
            with self.guard:
                wanted = search is self.search
                if wanted:
                    search.set_result(device)
            if not wanted:
                device.close()

    def _forget_search(self):
        """Whatever Bluetooth still finds is not needed any more."""
        with self.guard:
            search, self.search = self.search, None
        if search and search.done() and not search.exception():
            threading.Thread(target=search.result().close, daemon=True).start()

    def _others(self):
        now = time.monotonic()
        return [name for name, until in self.not_ours.items() if until > now]

    def _listen(self, device):
        link = Link()
        known = False  # it has answered like our mic
        began = heard = said = time.monotonic()
        while self.running and not self.renew:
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
                if event == "status" and device.kind == "Bluetooth":  # it sends this only to an app it has allowed
                    self.settings["mic"] = device.key.hex()
                self._heard(event, value)
            if not known and now - began > NOT_OURS_SECONDS and device.kind == "USB":
                self.not_ours[device.name] = now + 60
                raise Lost("not the mic")

    def _heard(self, event, value):
        if event == "piece":
            self.tell("level", max(0.0, min(1.0, (max(speech.loudness(value)) + 50) / 40)))
        elif event == "start":
            self.tell("activity", "listening")
        elif event in ("sound", "enter"):
            if not self.has_model:  # do not type it much later, somewhere else
                self.tell("problem", ("The speech model is not here yet", "The app cannot type before it is downloaded."))
                return
            if event == "sound" and not self.ready:
                self.tell("activity", "converting")  # as soon as the model is loaded
            self.jobs.put((event, value))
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
        while not self._start_speech():
            time.sleep(RETRY_SECONDS)
            if not self.running:
                return
        self.ready = True
        self.tell("activity", "ready")
        while self.running:
            job, sound = self.jobs.get()
            try:
                self._press_enter() if job == "enter" else self._convert(sound)
            except Problem as error:
                self.tell("problem", (error.title, error.fix))
            except Exception as error:  # one bad recording must not stop the app
                log.exception("job failed")
                self.tell("problem", ("That recording did not work", f"{type(error).__name__}. Please say it again."))

    def _start_speech(self):
        self.tell("activity", "starting")
        try:
            model = speech.find_model() or speech.reuse_model() or self._download()
            if not model:
                return False  # the app is closing
            self.has_model = True
            self.tell("activity", "starting")
            speech.start_whisper(model, self.settings["language"], self._use)
            return True
        except Problem as error:
            self.tell("problem", (error.title, error.fix))
        except Exception as error:
            log.exception("speech did not start")
            self.tell("problem", ("Speech to text did not start", f"{type(error).__name__}. The app tries again soon."))
        return False

    def _download(self):
        """Gets the model, as often as you cancel it and start it again. None if the app closes first."""
        go_on = lambda: self.running and self.may_download.is_set()  # noqa: E731
        while self.running:
            if not self.may_download.is_set():
                self.tell("no model", speech.part_here())
                self.may_download.wait()
            elif model := speech.download_model(lambda part: go_on() and self.tell("download", part), go_on):
                return model
        return None

    def _use(self, engine):
        """Knows the engine before it starts, so it can always be stopped. False if the app is closing."""
        self.engine = engine
        return self.running

    def _press_enter(self):
        if self.in_front:
            raise Problem("Click where the text should go", "This app was in front.")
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
