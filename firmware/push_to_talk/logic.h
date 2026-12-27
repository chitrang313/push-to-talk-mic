// Button and sound logic. No Arduino calls in here, so it can be tested on a PC.
#pragma once
#include <math.h>
#include <stddef.h>
#include <stdint.h>

// ---------- Button ----------
enum class Press {
  None,
  Down,     // just pressed: start keeping sound, so the first word is not lost
  Hold,     // held long enough: this is a real recording
  HoldEnd,  // released after a hold: recording finished
  Tap,      // a short press ended: throw the sound away. What it means comes later, when no other one follows
  One,      // it was one short press: new line
  Two,      // two: Enter
  Three     // three: bullet point
};

class Button {
 public:
  static const uint32_t DEBOUNCE_MS = 15;
  static const uint32_t HOLD_MS = 250;  // shorter than this is a tap
  static const uint32_t GAP_MS = 350;   // longest pause between two taps
  static const int MOST_TAPS = 3;       // after the last one there is nothing to wait for

  Press update(bool down, uint32_t now) {
    if (down != raw_) {
      raw_ = down;
      rawAt_ = now;
    }
    if (raw_ != stable_ && now - rawAt_ >= DEBOUNCE_MS) {
      stable_ = raw_;
      if (stable_) {
        downAt_ = rawAt_;
        held_ = other_ = false;
        return Press::Down;
      }
      if (held_) return Press::HoldEnd;
      tapUpAt_ = rawAt_;
      if (!other_) taps_++;
      return Press::Tap;
    }
    const bool over = !raw_ && !stable_ && (taps_ >= MOST_TAPS || now - tapUpAt_ > GAP_MS);
    const bool hold = stable_ && raw_ && !held_ && now - downAt_ >= HOLD_MS;
    if (taps_ && (over || hold)) return meaning();  // before a hold: first the new line, then you talk
    if (hold) {
      held_ = true;
      return Press::Hold;
    }
    return Press::None;
  }

  // This press was for something else.
  void ignore() {
    other_ = true;
    taps_ = 0;
  }

 private:
  Press meaning() {
    const int taps = taps_;
    taps_ = 0;
    return taps == 1 ? Press::One : taps == 2 ? Press::Two : Press::Three;
  }

  bool raw_ = false, stable_ = false, held_ = false, other_ = false;
  int taps_ = 0;
  uint32_t rawAt_ = 0, downAt_ = 0, tapUpAt_ = 0;
};

// ---------- Sound ----------
// Turns one 32-bit mic sample into 16-bit sound: removes the constant offset
// and low rumble (below about 80 Hz) and makes it 4 times louder.
class Cleaner {
 public:
  int16_t next(int32_t raw) {
    const float x = raw / 65536.0f * 4.0f;
    y_ = x - x_ + 0.969f * y_;
    x_ = x;
    if (y_ > 32767.0f) return 32767;
    if (y_ < -32768.0f) return -32768;
    return (int16_t)y_;
  }

 private:
  float x_ = 0, y_ = 0;
};

// Average loudness in dB. 0 is the loudest possible, quiet rooms are about -60.
class Loudness {
 public:
  void add(int16_t s) {
    sum_ += (double)s * s;
    count_++;
  }
  uint32_t count() const { return count_; }
  float takeDb() {
    const double rms = count_ ? sqrt(sum_ / count_) : 0;
    sum_ = 0;
    count_ = 0;
    return rms < 1 ? -90.0f : (float)(20 * log10(rms / 32768.0));
  }

 private:
  double sum_ = 0;
  uint32_t count_ = 0;
};

// Facts about one recording, for the "too quiet / good / too loud" answer.
class Recording {
 public:
  void add(int16_t s) {
    total_++;
    if (s == 32767 || s == -32768) clipped_++;
    window_.add(s);
    if (window_.count() == 800) {  // 50 ms
      const float db = window_.takeDb();
      if (db > loudest_) loudest_ = db;
    }
  }
  float loudestDb() const { return loudest_; }
  bool tooLoud() const { return clipped_ * 1000 > total_; }
  bool tooQuiet() const { return loudest_ < -46; }

 private:
  Loudness window_;
  float loudest_ = -90;
  uint32_t total_ = 0, clipped_ = 0;
};

// ---------- Is the mic wired correctly? ----------
enum class Mic { Waiting, Ok, WrongSide, NoData, StuckHigh };

class MicCheck {
 public:
  void add(int32_t left, int32_t right) {
    l_.add(left);
    r_.add(right);
  }
  Mic take() {
    const bool l = l_.alive(), r = r_.alive();
    const bool high = l_.lo == -1 && l_.hi == -1;
    l_ = Side();
    r_ = Side();
    if (l) return Mic::Ok;
    if (r) return Mic::WrongSide;
    return high ? Mic::StuckHigh : Mic::NoData;
  }

 private:
  struct Side {
    int32_t lo = INT32_MAX, hi = INT32_MIN;
    void add(int32_t raw) {
      const int32_t v = raw >> 8;  // the mic sends 24 bits
      if (v < lo) lo = v;
      if (v > hi) hi = v;
    }
    // Even in a silent room a working mic moves by more than 1000.
    bool alive() const { return hi > lo && (int64_t)hi - lo > 200; }
  } l_, r_;
};

// Squeezes sound to a quarter (IMA ADPCM), so it fits through Bluetooth.
struct Squeezer {
  int last = 0, index = 0;

  uint8_t next(int16_t sample) {
    static const int8_t MOVE[8] = {-1, -1, -1, -1, 2, 4, 6, 8};
    static const int16_t STEP[89] = {
      7, 8, 9, 10, 11, 12, 13, 14, 16, 17, 19, 21, 23, 25, 28, 31, 34, 37, 41, 45, 50, 55, 60, 66, 73, 80, 88, 97, 107,
      118, 130, 143, 157, 173, 190, 209, 230, 253, 279, 307, 337, 371, 408, 449, 494, 544, 598, 658, 724, 796, 876, 963,
      1060, 1166, 1282, 1411, 1552, 1707, 1878, 2066, 2272, 2499, 2749, 3024, 3327, 3660, 4026, 4428, 4871, 5358, 5894,
      6484, 7132, 7845, 8630, 9493, 10442, 11487, 12635, 13899, 15289, 16818, 18500, 20350, 22385, 24623, 27086, 29794,
      32767};
    const int step = STEP[index];
    int diff = sample - last, change = step >> 3;
    uint8_t code = 0;
    if (diff < 0) code = 8, diff = -diff;
    if (diff >= step) code |= 4, diff -= step, change += step;
    if (diff >= step >> 1) code |= 2, diff -= step >> 1, change += step >> 1;
    if (diff >= step >> 2) code |= 1, change += step >> 2;
    last += code & 8 ? -change : change;
    last = last > 32767 ? 32767 : last < -32768 ? -32768 : last;
    index += MOVE[code & 7];
    index = index < 0 ? 0 : index > 88 ? 88 : index;
    return code;
  }

  // Two samples become one byte.
  void squeeze(const int16_t *samples, size_t count, uint8_t *to) {
    for (size_t i = 0; i + 1 < count; i += 2) {
      const uint8_t low = next(samples[i]);
      *to++ = low | next(samples[i + 1]) << 4;
    }
  }
};

// Checksum, so the PC knows that a recording arrived complete.
// To add a next piece, give it the checksum so far.
inline uint32_t crc32(const uint8_t *data, size_t len, uint32_t crc = 0) {
  crc = ~crc;
  while (len--) {
    crc ^= *data++;
    for (int i = 0; i < 8; i++) crc = (crc >> 1) ^ (0xEDB88320 & (0 - (crc & 1)));
  }
  return ~crc;
}
