// Push-to-talk mic for the ESP32-S3 N16R8.
// Sends your voice to the PC while you hold the button, and tests the wires at start.
//
// Easiest way to load it: run mic.ps1 in the folder above.
// With Arduino IDE instead: Tools > Board "ESP32S3 Dev Module",
// USB CDC On Boot "Enabled", PSRAM "OPI PSRAM", Flash Size "16MB".

#include <ESP_I2S.h>
#include <Preferences.h>
#include <driver/gpio.h>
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
const uint32_t YELLOW = 0x281800, PURPLE = 0x200020, READY = 0x000600;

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

// ---------- Text goes to both USB sockets, so either one works ----------
struct BothPorts : public Print {
  size_t write(uint8_t c) override { return write(&c, 1); }
  size_t write(const uint8_t *data, size_t len) override {
    HWCDCSerial.write(data, len);
    Serial0.write(data, len);
    return len;
  }
} out;

struct Port {
  Stream *stream;
  char line[16] = "";
  uint8_t len = 0;
  uint32_t heardAt = 0;
  bool app = false;   // a program on the PC is listening on this socket
  bool live = false;  // it is push_to_talk.py, which wants the sound while you talk
  bool sending = false;
  size_t sent = 0;   // sound samples sent so far
  uint32_t crc = 0;  // checksum of them
} ports[2] = {{&HWCDCSerial}, {&Serial0}};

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

void updateLed() {
  const uint32_t now = millis();
  if (recording) led(RED);
  else if ((int32_t)(flashEnd - now) > 0) led((now - flashStart) % 300 < 180 ? flashColour : OFF);
  else if (mic == Mic::Ok) led(READY);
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
    p.sent = p.crc = 0;
    if (p.sending) p.stream->print("\n@START\n");
  }
}

// Sends at most 512 samples, so reading the mic never has to wait long.
void sendLive(Port &p, size_t upTo) {
  if (!p.sending || p.sent >= upTo) return;
  const size_t count = min(upTo - p.sent, (size_t)512);
  const uint8_t *data = (const uint8_t *)(sound + p.sent);
  p.stream->printf("@S %u\n", (unsigned)(count * 2));
  p.sending = sendAll(*p.stream, data, count * 2);
  p.crc = crc32(data, count * 2, p.crc);
  p.sent += count;
}

void finishLive() {
  for (Port &p : ports) {
    while (p.sending && p.sent < soundLen) sendLive(p, soundLen);
    if (p.sending) p.stream->printf("@END %u %08X\n", (unsigned)(soundLen * 2), (unsigned)p.crc);
    p.sending = false;
  }
}

// ---------- Main parts ----------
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
  flash(good ? GREEN : YELLOW, 2);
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
      break;
    case Press::None: break;
  }
  if (recording && soundLen >= soundMax) {
    out.println("\r\nThe test stops at the longest recording it can keep.");
    finishRecording();
  }
}

void readCommands() {
  for (Port &p : ports) {
    while (p.stream->available()) {
      const char c = p.stream->read();
      if (c != '\n' && c != '\r') {
        if (p.len < sizeof(p.line) - 1) p.line[p.len++] = c;
        continue;
      }
      p.line[p.len] = 0;
      p.len = 0;
      const bool live = !strcmp(p.line, "live");
      if (live || !strcmp(p.line, "app")) {  // push_to_talk.py or mic.ps1, every 2 seconds
        p.live = live;
        p.heardAt = millis();
        if (!p.app) {
          p.app = true;
          printReport();
        }
      } else if (!strcmp(p.line, "?")) {
        printReport();
      }
    }
    if (p.app && millis() - p.heardAt > 8000) p.app = false;
  }
}

void checkHardware() {
  static uint32_t last = 0, lastProblem = 0;
  if (recording || capturing || millis() - last < 500) return;
  last = millis();

  const float db = meter.takeDb();
  const Mic now = micStarted ? micCheck.take() : Mic::NoData;
  if (now != mic || (now != Mic::Ok && millis() - lastProblem > 5000)) {
    mic = now;
    lastProblem = millis();
    out.println();
    printMic();
  }

  const bool was = batteryOn();
  batteryVolts = readBattery();
  if (was != batteryOn()) {
    out.println();
    printBattery();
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

  // LED test: red, green, blue, then the battery colour.
  for (uint32_t c : {RED, GREEN, BLUE}) {
    led(c);
    delay(500);
  }
  batteryVolts = readBattery();
  if (!HWCDCSerial.isPlugged()) {
    led(OFF);
    delay(300);
    led(batteryColour());
    delay(1500);
    if (batteryOn()) store.putFloat("volts", batteryVolts);
  }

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
  for (int i = 0; i < 50; i++) readMic();    // the mic needs a moment after power-on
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
  updateLed();
}
