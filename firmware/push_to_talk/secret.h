// Keeps your voice private in the air. Only the app and this board can read what they send each other.
//
//   app -> board   1, the app's lasting key, a fresh key
//   board -> app   2, the board's lasting key, a fresh key, proof
//   both ways      3, counter, locked message, seal
//
// The keys are X25519, the messages are locked with AES-256-GCM. The fresh keys are used once, so an old
// recording of the radio cannot be opened later. app/secret.py does the same on the PC.
#ifndef SECRET_H
#define SECRET_H

#include <Preferences.h>
#include <esp_random.h>
#include <mbedtls/ecp.h>
#include <mbedtls/gcm.h>
#include <mbedtls/hkdf.h>
#include <mbedtls/sha256.h>

class Secret {
 public:
  static const size_t KEY = 32, SEAL = 16;
  static const size_t HELLO = 1 + 2 * KEY, ANSWER = HELLO + 1 + SEAL;
  static const size_t EXTRA = 5 + SEAL;  // what locking adds to a message

  // Start Bluetooth first: the radio makes the random numbers truly random.
  void begin(Preferences &store) {
    mbedtls_ecp_group_init(&curve);
    mbedtls_ecp_group_load(&curve, MBEDTLS_ECP_DP_CURVE25519);
    mbedtls_gcm_init(&in);
    mbedtls_gcm_init(&out);
    if (store.getBytes("key", own.secret, KEY) != KEY) {
      esp_fill_random(own.secret, KEY);
      store.putBytes("key", own.secret, KEY);
    }
    multiply(own.open, own.secret, nullptr);
    makeFresh();
  }

  // This board's lasting key. It tells one mic from another.
  const uint8_t *board() const { return own.open; }

  // Whose app is talking. It is certain only after a message from it could be unlocked.
  const uint8_t *app() const { return proven ? peer : nullptr; }
  void forget() { ready = proven = false; }

  // Makes the fresh key for the next answer. It takes 0.1 s, so do it after sending an answer.
  void makeFresh() {
    esp_fill_random(fresh.secret, KEY);
    multiply(fresh.open, fresh.secret, nullptr);
  }

  // Reads the app's first message and writes ANSWER bytes for it. False if the message is wrong.
  bool answer(const uint8_t *hello, size_t len, uint8_t *reply) {
    forget();
    if (len != HELLO || hello[0] != 1) return false;
    const uint8_t *lasting = hello + 1, *once = hello + 1 + KEY;
    reply[0] = 2;
    memcpy(reply + 1, own.open, KEY);
    memcpy(reply + 1 + KEY, fresh.open, KEY);

    uint8_t mixed[3 * KEY], both[2 * HELLO], salt[32], keys[2 * KEY];
    bool good = multiply(mixed, fresh.secret, once) && multiply(mixed + KEY, fresh.secret, lasting) &&
                multiply(mixed + 2 * KEY, own.secret, once);
    memcpy(both, hello, HELLO);
    memcpy(both + HELLO, reply, HELLO);
    good = good && !mbedtls_sha256(both, sizeof(both), salt, 0) &&
           !mbedtls_hkdf(mbedtls_md_info_from_type(MBEDTLS_MD_SHA256), salt, sizeof(salt), mixed, sizeof(mixed),
                         (const uint8_t *)"push-to-talk mic", 16, keys, sizeof(keys)) &&
           newKey(&in, keys) && newKey(&out, keys + KEY);
    if (good) {
      const uint8_t zero[12] = {}, proof = 'P';  // the board's hardware cannot lock an empty message
      good = !mbedtls_gcm_crypt_and_tag(&out, MBEDTLS_GCM_ENCRYPT, 1, zero, 12, nullptr, 0, &proof, reply + HELLO, SEAL,
                                        reply + HELLO + 1);
      memcpy(peer, lasting, KEY);
      sent = heard = 0;
    }
    memset(mixed, 0, sizeof(mixed));
    memset(keys, 0, sizeof(keys));
    return ready = good;
  }

  // Locks a message. The result is EXTRA bytes longer. Returns its length, 0 if there is no app.
  size_t lock(const uint8_t *text, size_t len, uint8_t *packet) {
    if (!ready || ++sent == 0) return 0;
    uint8_t nonce[12] = {};
    packet[0] = 3;
    memcpy(packet + 1, &sent, 4);
    memcpy(nonce, &sent, 4);
    return mbedtls_gcm_crypt_and_tag(&out, MBEDTLS_GCM_ENCRYPT, len, nonce, 12, packet, 5, text, packet + 5, SEAL,
                                     packet + 5 + len) ? 0 : len + EXTRA;
  }

  // Unlocks a message. Returns its length, or 0 if it is changed, repeated or from someone else.
  size_t unlock(const uint8_t *packet, size_t len, uint8_t *text) {
    uint32_t count;
    uint8_t nonce[12] = {};
    if (!ready || len <= EXTRA || packet[0] != 3) return 0;
    memcpy(&count, packet + 1, 4);
    memcpy(nonce, &count, 4);
    len -= EXTRA;
    if (count <= heard ||
        mbedtls_gcm_auth_decrypt(&in, len, nonce, 12, packet, 5, packet + 5 + len, SEAL, packet + 5, text)) return 0;
    heard = count;
    proven = true;
    return len;
  }

 private:
  struct Pair {
    uint8_t secret[KEY], open[KEY];
  } own, fresh;
  uint8_t peer[KEY];
  mbedtls_ecp_group curve;
  mbedtls_gcm_context in, out;
  uint32_t sent = 0, heard = 0;
  bool ready = false, proven = false;

  static int chance(void *, unsigned char *bytes, size_t len) {
    esp_fill_random(bytes, len);
    return 0;
  }

  // The board's hardware keeps parts of an old key, so each key gets a new start.
  static bool newKey(mbedtls_gcm_context *lock, const uint8_t *key) {
    mbedtls_gcm_free(lock);
    mbedtls_gcm_init(lock);
    return !mbedtls_gcm_setkey(lock, MBEDTLS_CIPHER_ID_AES, key, 256);
  }

  // X25519 (RFC 7748). Without a point it gives the open key that belongs to the secret one.
  bool multiply(uint8_t *result, const uint8_t *secret, const uint8_t *point) {
    uint8_t number[KEY];
    memcpy(number, secret, KEY);
    number[0] &= 248;
    number[31] = (number[31] & 127) | 64;
    mbedtls_mpi d;
    mbedtls_ecp_point p, r;
    mbedtls_mpi_init(&d);
    mbedtls_ecp_point_init(&p);
    mbedtls_ecp_point_init(&r);
    size_t len = 0;
    const bool good = !mbedtls_mpi_read_binary_le(&d, number, KEY) &&
                      !(point ? mbedtls_ecp_point_read_binary(&curve, &p, point, KEY) : mbedtls_ecp_copy(&p, &curve.G)) &&
                      !mbedtls_ecp_mul(&curve, &r, &d, &p, chance, nullptr) &&
                      !mbedtls_ecp_point_write_binary(&curve, &r, MBEDTLS_ECP_PF_UNCOMPRESSED, &len, result, KEY) && len == KEY;
    mbedtls_mpi_free(&d);
    mbedtls_ecp_point_free(&p);
    mbedtls_ecp_point_free(&r);
    memset(number, 0, sizeof(number));
    return good;
  }
};

#endif
