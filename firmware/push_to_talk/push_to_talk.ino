// Push-to-talk mic for the ESP32-S3 N16R8.
// Sends your voice to the PC while you hold the button, and tests the wires at start.
//
// Easiest way to load it: run mic.ps1 in the folder above.
// With Arduino IDE instead: Tools > Board "ESP32S3 Dev Module",
// USB CDC On Boot "Enabled", PSRAM "OPI PSRAM", Flash Size "16MB",
// Partition Scheme "16M Flash (3MB APP/9.9MB FATFS)".
//
// What it sends to the app, by Bluetooth or USB. Every message starts with @:
//   @STATUS <mic> <battery volts>   mic: OK, NODATA, STUCK, SIDE or WAIT. 0.00 volts = USB power
//   @APPROVE                        a new computer: press the button to allow it
//   @START ... @END                 a recording, sent while the button is held
//   @ENTER                          the button was pressed twice
//   @MIC <key>                      by USB only: this board's key, so the app knows it again by Bluetooth

#include <ESP_I2S.h>
#include <Preferences.h>
#include <driver/gpio.h>
#include "bluetooth.h"
#include "logic.h"

#if !defined(ARDUINO_USB_MODE) || ARDUINO_USB_MODE != 1
#error "Set Tools > USB Mode to 'Hardware CDC and JTAG'."
#endif
#if !ARDUINO_USB_CDC_ON_BOOT
#error "Set Tools > USB CDC On Boot to 'Enabled'."
#endif

// Same pins as the wiring page.
const int PIN_MIC_SD = 4;
const int PIN_MIC_SCK = 5;
const int PIN_MIC_WS = 6;
const int PIN_BUTTON = 7;
const int PIN_BATTERY = 10;
const int PIN_LED = 48;

const uint32_t RATE = 16000;  // sound samples per second, what Whisper uses
const uint32_t MAX_SECONDS = 30;
const size_t CLICK = RATE * 40 / 1000;  // 40 ms cut from the end: the click of the button being released
const float BATTERY_FIX = 1.00f;  // multimeter volts / printed volts

const uint32_t OFF = 0x000000, RED = 0x300000, GREEN = 0x002800, BLUE = 0x000030;
const uint32_t YELLOW = 0x281800, PURPLE = 0x200020;
const uint32_t READY = 0x000600, NO_PC = 0x000006;  // dim green, dim blue

BleLink ble;
I2SClass i2s;
Preferences store;
Button button;
Cleaner cleaner;
Loudness meter;
MicCheck micCheck;
Mic mic = Mic::Waiting;

int16_t *sound = nullptr;  // the recording, kept in the S3's memory
size_t soundMax = 0, soundLen = 0;
bool micStarted = false, capturing = false, recording = false, buttonStuck = false;
float batteryVolts = 0;

// ---------- The ways to a PC ----------
struct Port {
  Stream *stream;
  char line[72] = "";
  uint8_t len = 0;
  uint32_t heardAt = 0;
  bool app = false;   // a program on the PC is listening here
  bool live = false;  // it is the app, which wants the sound while you talk
  bool sending = false;
  size_t sent = 0;   // sound samples sent so far
  size_t bytes = 0;  // and the bytes that took
  uint32_t crc = 0;  // checksum of the bytes
  Squeezer squeezer = {};
} ports[3] = {{&HWCDCSerial}, {&Serial0}, {&ble}};
Port &wireless = ports[2];

// The cable goes first. The mic talks to one computer at a time.
bool cableApp() { return (ports[0].app && ports[0].live) || (ports[1].app && ports[1].live); }

bool pcReady() { return ports[0].app || ports[1].app || ports[2].app; }

// Text for people. It goes to both USB sockets, but not where the app is listening.
struct Text : public Print {
  size_t write(uint8_t c) override { return write(&c, 1); }
  size_t write(const uint8_t *data, size_t len) override {
    for (Port &p : ports) {
      if (&p != &wireless && !p.live) p.stream->write(data, len);
    }
    return len;
  }
} out;

void tellApp(const char *message) {
  for (Port &p : ports) {
    if (p.app && p.live) p.stream->print(message);
  }
}

// ---------- Apps that may use the mic over Bluetooth ----------
uint8_t apps[4][Secret::KEY] = {};  // the newest first
bool askApproval = false;           // a new app waits for a press of the button
uint32_t askedAt = 0;

bool approved(const uint8_t *app) {
  for (const auto &known : apps) {
    if (app && !memcmp(known, app, Secret::KEY)) return true;
  }
  return false;
}

void approve(const uint8_t *app) {
  if (!app || approved(app)) return;
  memmove(apps[1], apps[0], sizeof(apps) - sizeof(apps[0]));
  memcpy(apps[0], app, Secret::KEY);
  store.putBytes("apps", apps, sizeof(apps));
}

// ---------- LED ----------
uint32_t ledNow = 0xFFFFFFFF, flashColour = OFF, flashStart = 0, flashEnd = 0;

void led(uint32_t c) {
  if (c == ledNow) return;
  ledNow = c;
  rgbLedWrite(PIN_LED, c >> 16, (c >> 8) & 255, c & 255);
}

void flash(uint32_t colour, int times) {
  flashColour = colour;
  flashStart = millis();
  flashEnd = flashStart + times * 300;
}

uint32_t batteryColour();
bool batteryOn();

// At start: red, green and blue to test the LED, then how full the battery is. The mic works meanwhile.
bool startLights(uint32_t now) {
  static bool over = false;
  static const uint32_t start = now;
  now -= start;
  if (over) return false;
  if (now < 750) led(now < 250 ? RED : now < 500 ? GREEN : BLUE);
  else if (now < 2550 && !HWCDCSerial.isPlugged()) led(now < 1050 ? OFF : batteryColour());
  else {
    over = true;
    if (batteryOn() && !HWCDCSerial.isPlugged()) store.putFloat("volts", batteryVolts);
  }
  return !over;
}

void updateLed() {
  const uint32_t now = millis();
  if (recording) led(RED);
  else if ((int32_t)(flashEnd - now) > 0) led((now - flashStart) % 300 < 180 ? flashColour : OFF);
  else if (askApproval) led(now % 600 < 300 ? BLUE : OFF);
  else if (startLights(now)) return;
  else if (mic == Mic::Ok) led(pcReady() ? READY : NO_PC);
  else if (mic == Mic::Waiting) led(OFF);
  else led(now % 1000 < 500 ? YELLOW : OFF);
}

// ---------- Battery ----------
float readBattery() {
  analogReadMilliVolts(PIN_BATTERY);  // first reading settles the input
  uint32_t sum = 0;
  for (int i = 0; i < 16; i++) sum += analogReadMilliVolts(PIN_BATTERY);
  return sum / 16 * 2 / 1000.0f * BATTERY_FIX;  // two equal resistors halve it
}

bool batteryOn() { return batteryVolts > 2.5f; }

uint32_t batteryColour() {
  if (!batteryOn()) return PURPLE;
  return batteryVolts >= 3.85f ? GREEN : batteryVolts >= 3.6f ? YELLOW : RED;
}

void printBattery() {
  if (batteryOn() && HWCDCSerial.isPlugged()) {
    out.println("BATTERY  STOP: the slide switch is ON while USB is in. Turn the switch off.");
  } else if (batteryOn()) {
    out.printf("BATTERY  %.2f V\r\n", batteryVolts);
  } else {
    const float last = store.getFloat("volts", 0);
    if (last > 0) out.printf("BATTERY  switch is off (correct with USB in). Last reading on battery: %.2f V\r\n", last);
    else out.println("BATTERY  switch is off (correct with USB in). Not tested yet: run it once from the battery.");
  }
}

// ---------- Messages ----------
void printMic() {
  switch (mic) {
    case Mic::Waiting: break;
    case Mic::Ok: out.println("MIC      OK"); break;
    case Mic::WrongSide: out.println("MIC      works, but L/R is not on GND. Check the L/R wire."); break;
    case Mic::NoData:
      out.println("MIC      no data. Check VDD to 3V3, GND to GND, SCK to 5, WS to 6, SD to 4.");
      break;
    case Mic::StuckHigh: out.println("MIC      the SD wire (pin 4) is stuck high. It may be touching 3V3."); break;
  }
}

void sendStatus() {
  const char *name = mic == Mic::Ok ? "OK" : mic == Mic::WrongSide ? "SIDE" : mic == Mic::NoData ? "NODATA"
                   : mic == Mic::StuckHigh ? "STUCK" : "WAIT";
  char message[40];
  snprintf(message, sizeof(message), "@STATUS %s %.2f\n", name, batteryOn() ? batteryVolts : 0.0f);
  tellApp(message);
}

void printReport() {
  out.println();
  out.println("=== Push-to-talk mic test ===");
  if (soundMax >= RATE * MAX_SECONDS) out.println("BOARD    OK");
  else out.println("BOARD    extra memory not found. Set PSRAM to 'OPI PSRAM' and load again.");
  if (esp_reset_reason() == ESP_RST_BROWNOUT) {
    out.println("POWER    it restarted because the voltage dropped. Check the 5.0 V setting and the wires.");
  }
  if (!micStarted) out.println("MIC      the S3 could not start its sound input. Press RST and try again.");
  printMic();
  if (buttonStuck) out.println("BUTTON   reads pressed all the time. Use two legs at opposite corners.");
  else out.println("BUTTON   ready. Hold it and talk. Press twice quickly for Enter.");
  printBattery();
}

// ---------- Sending a recording to the PC ----------
bool sendAll(Stream &s, const uint8_t *data, size_t len) {
  uint32_t lastProgress = millis();
  while (len) {
    const size_t n = s.write(data, len < 1024 ? len : 1024);
    data += n;
    len -= n;
    if (n) lastProgress = millis();
    else if (millis() - lastProgress > 2000) return false;
  }
  return true;
}

void sendRecording() {
  const uint8_t *data = (const uint8_t *)sound;
  const size_t bytes = soundLen * 2;
  for (Port &p : ports) {
    if (!p.app || p.live) continue;
    p.stream->printf("@WAV %u %u %08X\n", (unsigned)bytes, (unsigned)RATE, (unsigned)crc32(data, bytes));
    sendAll(*p.stream, data, bytes);
    p.stream->print("\r\n");
    p.heardAt = millis();  // sending can take longer than the time limit
  }
}

// ---------- Sending the sound while you talk ----------
void startLive() {
  for (Port &p : ports) {
    p.sending = p.app && p.live;
    p.sent = p.bytes = p.crc = 0;
    p.squeezer = Squeezer();
    if (p.sending) p.sending = p.stream->print(&p == &wireless ? "@START SQUEEZED\n" : "\n@START\n") > 0;
  }
}

// Sends at most 512 samples, so reading the mic never has to wait long.
void sendByCable(Port &p, size_t upTo) {
  const size_t count = min(upTo - p.sent, (size_t)512);
  const uint8_t *data = (const uint8_t *)(sound + p.sent);
  p.stream->printf("@S %u\n", (unsigned)(count * 2));
  p.sending = sendAll(*p.stream, data, count * 2);
  p.crc = crc32(data, count * 2, p.crc);
  p.bytes += count * 2;
  p.sent += count;
}

// Sends one packet. If Bluetooth is busy the sound simply stays in memory until the next try.
void sendByAir(Port &p, size_t upTo) {
  const size_t waiting = (upTo - p.sent) & ~1u;
  if (waiting < 464 && recording) return;  // fill the packet: 464 samples are 29 ms
  const size_t room = ble.biggestPacket();
  if (!room) {  // out of reach
    p.sending = false;
    return;
  }
  const size_t bytes = min(waiting / 2, room - 8);
  uint8_t packet[512];
  const size_t head = sprintf((char *)packet, "@Q %u\n", (unsigned)bytes);
  Squeezer next = p.squeezer;
  next.squeeze(sound + p.sent, bytes * 2, packet + head);
  if (!ble.send(packet, head + bytes)) {
    p.sending = ble.connected();
    return;
  }
  p.squeezer = next;
  p.crc = crc32(packet + head, bytes, p.crc);
  p.bytes += bytes;
  p.sent += bytes * 2;
}

void sendLive(Port &p, size_t upTo) {
  if (!p.sending || p.sent + 1 >= upTo) return;
  if (&p == &wireless) sendByAir(p, upTo);
  else sendByCable(p, upTo);
}

void finishLive() {
  const uint32_t start = millis();
  for (Port &p : ports) {
    while (p.sending && p.sent + 1 < soundLen) {
      const size_t before = p.sent;
      sendLive(p, soundLen);
      if (p.sent == before) delay(2);  // Bluetooth was busy
      if (millis() - start > 8000) p.sending = false;
    }
    while (p.sending && !p.stream->printf("@END %u %08X\n", (unsigned)p.bytes, (unsigned)p.crc)) {
      if (millis() - start > 8000 || (&p == &wireless && !ble.connected())) break;
    }
    p.sending = false;
  }
}

// ---------- Main parts ----------
void heardProgram(Port &p, bool live);

void readMic() {
  static int32_t frames[160][2];  // 10 ms, left and right
  if (!micStarted) {
    delay(10);
    return;
  }
  const size_t count = i2s.readBytes((char *)frames, sizeof(frames)) / sizeof(frames[0]);
  for (size_t i = 0; i < count; i++) {
    micCheck.add(frames[i][0], frames[i][1]);
    const int16_t s = cleaner.next(frames[i][mic == Mic::WrongSide ? 1 : 0]);
    meter.add(s);
    if (capturing && soundLen < soundMax) sound[soundLen++] = s;
  }
}

void finishRecording() {
  recording = capturing = false;
  soundLen -= min(soundLen, CLICK);
  finishLive();
  Recording take;
  for (size_t i = 0; i < soundLen; i++) take.add(sound[i]);
  const bool good = !take.tooLoud() && !take.tooQuiet();
  flash(!pcReady() ? RED : good ? GREEN : YELLOW, pcReady() ? 2 : 4);  // red blinks: no PC got it
  out.printf("\r\nRECORDED %.1f seconds, loudest part %.0f dB: %s\r\n", soundLen / (float)RATE, take.loudestDb(),
             mic == Mic::NoData || mic == Mic::StuckHigh ? "no sound, fix the mic wires first"
             : take.tooLoud()  ? "too loud, hold it farther away"
             : take.tooQuiet() ? "too quiet, hold it closer or check the mic hole is open"
                               : "good level");
  sendRecording();
}

void handleButton() {
  const bool down = digitalRead(PIN_BUTTON) == LOW;
  if (buttonStuck) {
    if (down) return;
    buttonStuck = false;
    out.println("\r\nBUTTON   released, now OK");
  }
  switch (button.update(down, millis())) {
    case Press::Down:
      if (askApproval) {
        if (millis() - askedAt < 1000) break;  // you wanted to talk, and had no time to see the question
        approve(ble.app());
        askApproval = false;
        flash(GREEN, 2);
        heardProgram(wireless, true);
        break;
      }
      soundLen = 0;
      capturing = soundMax > 0;
      break;
    case Press::Hold:
      recording = capturing;
      if (recording) {
        out.println("\r\nBUTTON   held: recording...");
        startLive();
      }
      break;
    case Press::HoldEnd:
      if (recording) finishRecording();
      break;
    case Press::Tap:
      capturing = false;
      out.println("\r\nBUTTON   short press");
      break;
    case Press::Double:
      capturing = false;
      flash(BLUE, 1);
      out.println("\r\nBUTTON   double press = ENTER");
      tellApp("@ENTER\n");
      break;
    case Press::None: break;
  }
  if (recording && soundLen >= soundMax) {
    out.println("\r\nThe test stops at the longest recording it can keep.");
    finishRecording();
  }
}

// A program on the PC says every 2 seconds that it is listening.
void heardProgram(Port &p, bool live) {
  if (&p == &wireless && cableApp()) return;
  if (&p == &wireless && !approved(ble.app())) {
    if (!askApproval) askedAt = millis();
    askApproval = true;
    p.stream->print("@APPROVE\n");
    return;
  }
  const bool isNew = !p.app;
  p.live = live;
  p.heardAt = millis();
  p.app = true;
  if (&p != &wireless && live && ble.connected()) {
    ble.drop();
    wireless.app = wireless.sending = askApproval = false;
  }
  if (isNew && live) sendStatus();
  if (isNew && !live) printReport();
}

// Whoever has the cable may use the mic by Bluetooth too, without pressing the button.
void swapKeys(Port &p) {
  uint8_t app[Secret::KEY];
  if (strlen(p.line) != 4 + 2 * sizeof(app)) return;
  for (size_t i = 0; i < sizeof(app); i++) {
    if (sscanf(p.line + 4 + 2 * i, "%2hhx", &app[i]) != 1) return;
  }
  approve(app);
  char hex[2 * Secret::KEY + 1];
  for (size_t i = 0; i < Secret::KEY; i++) sprintf(hex + 2 * i, "%02x", ble.board()[i]);
  p.stream->printf("@MIC %s\n", hex);
}

void readCommands() {
  if (!ble.connected()) wireless.app = wireless.sending = askApproval = false;
  for (Port &p : ports) {
    while (p.stream->available()) {
      const char c = p.stream->read();
      if (c != '\n' && c != '\r') {
        if (p.len < sizeof(p.line) - 1) p.line[p.len++] = c;
        continue;
      }
      p.line[p.len] = 0;
      p.len = 0;
      if (!strcmp(p.line, "live")) heardProgram(p, true);  // the app
      else if (!strcmp(p.line, "app")) heardProgram(p, false);  // mic.ps1
      else if (!strcmp(p.line, "status")) sendStatus();
      else if (!strcmp(p.line, "bye")) {  // the app closed
        p.app = p.live = false;
        if (&p == &wireless) ble.drop();  // Windows would hold the link for another 3 seconds
      }
      else if (!strncmp(p.line, "key ", 4) && &p != &wireless) swapKeys(p);
      else if (!strcmp(p.line, "?")) printReport();
    }
    if (p.app && millis() - p.heardAt > 8000) p.app = p.live = false;
  }
}

void checkHardware() {
  static uint32_t last = 0, lastProblem = 0, lastStatus = 0;
  if (recording || capturing || millis() - last < 500) return;
  last = millis();

  const float db = meter.takeDb();
  const Mic now = micStarted ? micCheck.take() : Mic::NoData;
  if (now != mic || (now != Mic::Ok && millis() - lastProblem > 5000)) {
    mic = now;
    lastProblem = millis();
    out.println();
    printMic();
    lastStatus = 0;
  }

  const bool was = batteryOn();
  batteryVolts = was ? batteryVolts * 0.9f + readBattery() * 0.1f : readBattery();
  if (was != batteryOn()) {
    out.println();
    printBattery();
    lastStatus = 0;
  }
  if (!lastStatus || millis() - lastStatus > 5000) {
    lastStatus = millis();
    sendStatus();
  }

  char bar[21];
  const int full = (int)((db + 70) / 3);  // -70 dB is empty, -10 dB is full
  for (int i = 0; i < 20; i++) bar[i] = i < full ? '#' : ' ';
  bar[20] = 0;
  out.printf("SOUND    |%s| %.0f dB  \r\n", bar, db);
}

void setup() {
  HWCDCSerial.begin(921600);
  Serial0.begin(921600);
  pinMode(PIN_BUTTON, INPUT_PULLUP);
  store.begin("mic-test");
  store.getBytes("apps", apps, sizeof(apps));
  ble.begin(store);  // first, so the app can already connect

  updateLed();  // the start lights
  batteryVolts = readBattery();

  sound = (int16_t *)ps_malloc(RATE * MAX_SECONDS * 2);
  soundMax = RATE * MAX_SECONDS;
  if (!sound) {  // no extra memory: keep 3 seconds in the normal memory
    soundMax = RATE * 3;
    sound = (int16_t *)malloc(soundMax * 2);
    if (!sound) soundMax = 0;
  }

  i2s.setPins(PIN_MIC_SCK, PIN_MIC_WS, -1, PIN_MIC_SD);
  micStarted = i2s.begin(I2S_MODE_STD, RATE, I2S_DATA_BIT_WIDTH_32BIT, I2S_SLOT_MODE_STEREO, I2S_STD_SLOT_BOTH);
  gpio_pulldown_en((gpio_num_t)PIN_MIC_SD);  // a loose SD wire then reads as "no data"
  for (int i = 0; i < 50; i++) {             // the mic needs a moment after power-on
    readMic();
    updateLed();
  }
  micCheck.take();
  meter.takeDb();

  buttonStuck = digitalRead(PIN_BUTTON) == LOW;
  printReport();
}

void loop() {
  readMic();  // waits for 10 ms of sound, which sets the pace
  readCommands();
  handleButton();
  if (recording && soundLen > CLICK) {
    for (Port &p : ports) sendLive(p, soundLen - CLICK);
  }
  checkHardware();
  ble.keepVisible(!cableApp());
  updateLed();
}
