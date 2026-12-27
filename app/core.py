"""Everything except the window: finds the mic, listens, converts and types.

It reports what happens by calling tell(event, value):

connection  "Bluetooth", "USB", "searching", "no bluetooth", "bluetooth stuck", "restarting",
            "other mic", "usb busy"
activity    "starting", "ready", "listening", "converting", "typed", "line", "enter", "bullet", "nothing",
            "approve"
level       0 to 1, how loud you talk
status      (mic, battery volts)
asleep      the mic saves its battery until you press its button
text        (what you said, seconds it took)
problem     (what is wrong, how to fix it)
download    (model, 0 to 1), or None if nothing is downloaded any more
no model    (model, 0 to 1): you cancelled the download, and this much of it is here
model       the one that is used from now on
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
from model import FIRST, MODELS
from problem import Problem
from secret import load_key
from spoken import BULLET, lay_out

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
        self.fresh = True  # the cursor is at the start of a line, as far as the app knows
        self.loaded = None  # the speech model that was loaded last
        self.given = None  # the one that the speech thread has, or gets next
        self.ready = False  # it is loaded
        self.changed = threading.Event()  # you chose, cancelled or closed something
        if settings["model"] not in MODELS:
            settings["model"] = FIRST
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
            threading.Thread(target=self._get_models, name="model", daemon=True),
        ]

    def start(self):
        for thread in self.threads:
            thread.start()

    def stop(self):
        """Leaves nothing behind: the mic is free again, and the speech program is gone."""
        self.running = False
        self.changed.set()
        self.jobs.put(("stop", None))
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

    def choose_model(self, key):
        """Uses this model from now on. If it has to be downloaded first, the old one goes on working meanwhile."""
        self.settings["model"], self.settings["download"] = key, True
        here = MODELS[key].find()
        self.tell("download", None if here else (key, MODELS[key].part()))
        self.changed.set()

    def download(self):
        self.choose_model(self.settings["model"])

    def cancel_download(self):
        """The window shows it at once, even if the internet hangs just now."""
        key = self.settings["model"]
        if self.given:
            self.settings["model"] = self.given
            self.tell("download", None)
        else:
            self.settings["download"] = False  # so it does not start by itself when the app opens again
            self.tell("no model", (key, MODELS[key].part()))
        self.changed.set()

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
                if event == "sleep":
                    self.tell("asleep", None)
                    raise Lost("asleep")
            if not known and now - began > NOT_OURS_SECONDS and device.kind == "USB":
                self.not_ours[device.name] = now + 60
                raise Lost("not the mic")

    def _heard(self, event, value):
        if event == "piece":
            self.tell("level", max(0.0, min(1.0, (max(speech.loudness(value)) + 50) / 40)))
        elif event == "start":
            self.tell("activity", "listening")
        elif event in ("sound", "line", "enter", "bullet"):
            if not self.given:  # do not type it much later, somewhere else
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

    # ---------- The speech model ----------
    def _get_models(self):
        """Gets the model you chose and hands it over to the speech thread."""
        self.tell("activity", "starting")
        while self.running:
            self.changed.clear()  # before reading the settings, so a change right now is not missed
            key = self.settings["model"]
            wait_seconds = None
            try:
                if key != self.given and self._get(key):
                    self.tell("download", None)
                    self.given = key
                    self.jobs.put(("model", key))
            except Problem as error:
                self.tell("problem", (error.title, error.fix))
                wait_seconds = RETRY_SECONDS
            except Exception as error:  # such as a virus scanner that holds the file
                log.exception("getting the model")
                self.tell("problem", ("The speech model did not arrive", f"{type(error).__name__}. The app tries again soon."))
                wait_seconds = RETRY_SECONDS
            self.changed.wait(wait_seconds)

    def _get(self, key):
        """True if this model is on this computer now."""
        model = MODELS[key]
        if model.find() or model.reuse():
            return True
        if not self.settings["download"]:
            self.tell("no model", (key, model.part()))
            return False

        def go_on():
            return self.running and self.settings["download"] and self.settings["model"] == key

        return bool(model.download(lambda part: go_on() and self.tell("download", (key, part)), go_on))

    # ---------- Speech to text ----------
    def _work(self):
        """Handles models, recordings and short presses one by one, in the order they came."""
        while self.running:
            job, value = self.jobs.get()
            try:
                if job == "model":
                    self._load(value)
                elif job == "sound":
                    self._convert(value)
                else:
                    self._short_press(job)
            except Problem as error:
                self.tell("problem", (error.title, error.fix))
            except Exception as error:  # one bad recording must not stop the app
                log.exception("job failed")
                self.tell("problem", ("That recording did not work", f"{type(error).__name__}. Please say it again."))

    def _load(self, key):
        self.ready = False
        self.tell("activity", "starting")
        if self.engine:
            self.engine.stop()  # first, because two models may not fit on the graphics card
        try:
            speech.start_whisper(MODELS[key].find(), self.settings["language"], self._use)
        except Exception as error:
            if self.running:
                self._did_not_load(key, error)
            return
        self.loaded, self.ready = key, True
        self.tell("model", key)
        self.tell("activity", "ready")

    def _did_not_load(self, key, error):
        log.error("%s did not load: %r", key, error)
        name = MODELS[key].name
        if self.loaded and self.loaded != key:
            self.tell("problem", (f"{name} does not work on this computer", f"The app goes on with {MODELS[self.loaded].name}."))
            if self.given == key:  # you have not chosen another one since
                self.given = self.settings["model"] = self.loaded
                self.jobs.put(("model", self.loaded))
            return
        title, fix = (error.title, error.fix) if isinstance(error, Problem) else ("Speech to text did not start", type(error).__name__)
        self.tell("problem", (title, fix + " The app tries again soon."))
        time.sleep(RETRY_SECONDS)
        if self.given == key:
            self.jobs.put(("model", key))

    def _use(self, engine):
        """Knows the engine before it starts, so it can always be stopped. False if the app is closing."""
        self.engine = engine
        return self.running

    def _short_press(self, job):
        if self.in_front:
            raise Problem("Click where the text should go", "This app was in front.")
        if job == "enter":
            press_enter()
        else:
            type_text("\n" if job == "line" else BULLET if self.fresh else "\n" + BULLET)
        self.fresh = job != "bullet"
        self.tell("activity", job)

    def _convert(self, sound):
        start = time.perf_counter()
        if not speech.has_speech(sound):
            self.tell("activity", "nothing")
            return
        self.tell("activity", "converting")
        choices = self.settings
        to_english = choices["write"] == "english" and MODELS[self.loaded].translates
        text = speech.speech_only(self.engine.text(sound, choices["language"], choices["words"], to_english))
        if not text:
            self.tell("activity", "nothing")
            return
        if choices["spoken"]:
            text = lay_out(text, self.fresh)
        self.tell("text", (text.strip(), time.perf_counter() - start))
        if self.in_front:
            raise Problem("Click where the text should go", "This app was in front. " + SAVED)
        type_text(text if choices["enter"] or text[-1].isspace() else text + " ")
        if choices["enter"]:
            press_enter()
        self.fresh = choices["enter"] or text.endswith("\n")
        self.tell("activity", "typed")
