// The Bluetooth link to the app. The rest of the program uses it like a serial port.
// Everything on it is locked, see secret.h.
#ifndef BLUETOOTH_H
#define BLUETOOTH_H

#include <BLEDevice.h>
#include <BLEServer.h>
#include <freertos/message_buffer.h>
#include <host/ble_gap.h>
#include <host/ble_hs.h>
#include "secret.h"

const char *const BLE_NAME = "Push-to-talk mic";
const int32_t SILENT_LIMIT = 8000;  // ms. The app says something every 2 seconds
const char *const BLE_SERVICE = "7a1c0001-52f4-4e0b-9c1d-5a7b3e9f2c10";
const char *const BLE_TO_PC = "7a1c0002-52f4-4e0b-9c1d-5a7b3e9f2c10";
const char *const BLE_FROM_PC = "7a1c0003-52f4-4e0b-9c1d-5a7b3e9f2c10";

class BleLink : public Stream, BLECharacteristicCallbacks {
 public:
  void begin(Preferences &store) {
    packets = xMessageBufferCreate(1024);
    text = xStreamBufferCreate(256, 1);
    BLEDevice::init(BLE_NAME);
    BLEDevice::setMTU(517);
    BLEService *service = BLEDevice::createServer()->createService(BLE_SERVICE);
    toPc = service->createCharacteristic(BLE_TO_PC, BLECharacteristic::PROPERTY_NOTIFY);
    service->createCharacteristic(BLE_FROM_PC, BLECharacteristic::PROPERTY_WRITE | BLECharacteristic::PROPERTY_WRITE_NR)
        ->setCallbacks(this);
    service->start();
    BLEAdvertising *advertising = BLEDevice::getAdvertising();
    advertising->addServiceUUID(BLE_SERVICE);
    advertising->setScanResponse(true);
    secret.begin(store);
    keepVisible(true);
  }

  // Call this often. A PC can find the board only while no PC is connected, here or by cable (then wanted
  // is false). After a link ends the board stays hidden for a moment: some Bluetooth adapters hang if they
  // connect again in the same instant.
  // The library alone does not manage this. It shows the board while an older adapter is still connected.
  void keepVisible(bool wanted) {
    const bool wasLinked = linked;
    linked = false;
    for (int i = 0; i <= CONFIG_BT_NIMBLE_MAX_CONNECTIONS; i++) {
      if (ble_gap_conn_find(i, nullptr)) continue;
      linked = true;
      // If an app crashes, Windows holds the link for about 25 seconds. Nobody could connect all that time.
      if (wasLinked && int32_t(millis() - heardAt) > SILENT_LIMIT) {  // signed: a word may arrive right now
        ble_gap_terminate(i, BLE_ERR_REM_USER_CONN_TERM);
        heardAt = millis();
      }
    }
    if (linked && !wasLinked) heardAt = millis();
    if (linked) lastLinked = millis();
    const bool show = wanted && !linked && (!lastLinked || millis() - lastLinked > 400);
    if (show == (bool)ble_gap_adv_active()) return;
    if (show) BLEDevice::startAdvertising();
    else BLEDevice::stopAdvertising();
  }

  // Connected to an app that has spoken. Asks the radio itself, so it is never out of date.
  bool connected() const { return link >= 0 && ble_gap_conn_find(link, nullptr) == 0; }

  // Ends the link.
  void drop() {
    if (connected()) ble_gap_terminate(link, BLE_ERR_REM_USER_CONN_TERM);
  }

  // Which app is connected: 32 bytes, or nothing until it has proven who it is.
  const uint8_t *app() const { return connected() ? secret.app() : nullptr; }

  const uint8_t *board() const { return secret.board(); }

  // How much one packet can carry. 0 if there is no link any more.
  size_t biggestPacket() const {
    const int room = link < 0 ? 0 : ble_att_mtu(link) - 3;
    return room < 100 ? 0 : min(room, 495) - Secret::EXTRA;
  }

  // Sends one packet. False means busy: nothing was sent, try again soon.
  bool send(const uint8_t *data, size_t len) {
    uint8_t packet[512];
    if (len + Secret::EXTRA > sizeof(packet) || busy()) return false;
    len = secret.lock(data, len, packet);
    return len && sendRaw(packet, len);
  }

  size_t write(uint8_t c) override { return write(&c, 1); }
  size_t write(const uint8_t *data, size_t len) override {
    for (int i = 0; i < 100 && connected(); i++) {
      if (send(data, len)) return len;
      delay(2);
    }
    return 0;
  }
  int available() override {
    if (!connected()) {
      secret.forget();
      xStreamBufferReset(text);
    }
    uint8_t packet[256], plain[256];
    while (const size_t len = xMessageBufferReceive(packets, packet, sizeof(packet), 0)) {
      if (packet[0] == 1) {
        uint8_t reply[Secret::ANSWER];
        xStreamBufferReset(text);
        if (secret.answer(packet, len, reply)) sendRaw(reply, sizeof(reply));
        secret.makeFresh();
      } else if (const size_t size = secret.unlock(packet, len, plain)) {
        xStreamBufferSend(text, plain, size, 0);
      }
    }
    return xStreamBufferBytesAvailable(text);
  }
  int read() override {
    uint8_t c;
    return xStreamBufferReceive(text, &c, 1, 0) ? c : -1;
  }
  int peek() override { return -1; }

 private:
  BLECharacteristic *toPc = nullptr;
  MessageBufferHandle_t packets = nullptr;  // as they came by radio
  StreamBufferHandle_t text = nullptr;      // unlocked
  Secret secret;
  volatile int link = -1;
  bool linked = false;             // to any PC, even one that says nothing
  volatile uint32_t heardAt = 0;   // when that PC last said something
  uint32_t lastLinked = 0;

  bool busy() const { return link < 0 || os_msys_num_free() < 6; }  // the link needs some memory for itself

  bool sendRaw(const uint8_t *data, size_t len) {
    os_mbuf *packet = ble_hs_mbuf_from_flat(data, len);
    return packet && ble_gatts_notify_custom(link, toPc->getHandle(), packet) == 0;
  }

  void onWrite(BLECharacteristic *c, ble_gap_conn_desc *d) override {
    heardAt = millis();
    if (d->conn_handle != link || c->getData()[0] == 1) {
      link = d->conn_handle;
      ble_gap_upd_params fast = {};
      fast.itvl_min = fast.itvl_max = 12;  // 15 ms, fast enough to send the voice live
      fast.supervision_timeout = 400;      // 4 seconds
      ble_gap_update_params(link, &fast);
    }
    xMessageBufferSend(packets, c->getData(), c->getLength(), 0);
  }
};

#endif
