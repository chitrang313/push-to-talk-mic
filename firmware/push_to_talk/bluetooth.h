// The Bluetooth link to the PC. The rest of the program uses it like a serial port.
#ifndef BLUETOOTH_H
#define BLUETOOTH_H

#include <BLEDevice.h>
#include <BLEServer.h>
#include <host/ble_gap.h>
#include <host/ble_hs.h>

const char *const BLE_NAME = "Push-to-talk mic";
const char *const BLE_SERVICE = "7a1c0001-52f4-4e0b-9c1d-5a7b3e9f2c10";
const char *const BLE_TO_PC = "7a1c0002-52f4-4e0b-9c1d-5a7b3e9f2c10";
const char *const BLE_FROM_PC = "7a1c0003-52f4-4e0b-9c1d-5a7b3e9f2c10";

class BleLink : public Stream, BLECharacteristicCallbacks {
 public:
  void begin() {
    received = xStreamBufferCreate(256, 1);
    BLEDevice::init(BLE_NAME);
    BLEDevice::setMTU(517);
    BLESecurity::setAuthenticationMode(true, false, true);  // remember the PC, encrypt everything
    BLEService *service = BLEDevice::createServer()->createService(BLE_SERVICE);
    toPc = service->createCharacteristic(BLE_TO_PC, BLECharacteristic::PROPERTY_NOTIFY);
    // Only an encrypted link may talk to the board, and it sends nothing before it is asked.
    service->createCharacteristic(BLE_FROM_PC, BLECharacteristic::PROPERTY_WRITE | BLECharacteristic::PROPERTY_WRITE_NR |
                                                 BLECharacteristic::PROPERTY_WRITE_ENC)->setCallbacks(this);
    service->start();
    BLEAdvertising *advertising = BLEDevice::getAdvertising();
    advertising->addServiceUUID(BLE_SERVICE);
    advertising->setScanResponse(true);
  }

  // Call this often. A PC can find the board only while no PC is connected. After a link ends the board
  // stays hidden for a moment: some Bluetooth adapters hang if they connect again in the same instant.
  // The library alone does not manage this. It shows the board while an older adapter is still connected.
  void keepVisible() {
    bool linked = false;
    for (int i = 0; i <= CONFIG_BT_NIMBLE_MAX_CONNECTIONS; i++) linked |= ble_gap_conn_find(i, nullptr) == 0;
    if (linked) lastLinked = millis();
    const bool show = !linked && millis() - lastLinked > 400;
    if (show == (bool)ble_gap_adv_active()) return;
    if (show) BLEDevice::startAdvertising();
    else BLEDevice::stopAdvertising();
  }

  // Connected to a PC whose app has spoken. Asks the radio itself, so it is never out of date.
  bool connected() const {
    ble_gap_conn_desc d;
    return link >= 0 && ble_gap_conn_find(link, &d) == 0;
  }

  // Which computer is connected. 0 until the link is encrypted.
  uint64_t computer() const {
    ble_gap_conn_desc d;
    if (link < 0 || ble_gap_conn_find(link, &d) || !d.sec_state.encrypted) return 0;
    uint64_t id = d.peer_id_addr.type + 1;
    for (uint8_t b : d.peer_id_addr.val) id = id << 8 | b;
    return id;
  }

  size_t biggestPacket() const { return min(link < 0 ? 20 : ble_att_mtu(link) - 3, 495); }

  // Sends one packet. False means busy: nothing was sent, try again soon.
  bool send(const uint8_t *data, size_t len) {
    if (link < 0 || os_msys_num_free() < 6) return false;  // the link needs some memory for itself
    os_mbuf *packet = ble_hs_mbuf_from_flat(data, len);
    return packet && ble_gatts_notify_custom(link, toPc->getHandle(), packet) == 0;
  }

  size_t write(uint8_t c) override { return write(&c, 1); }
  size_t write(const uint8_t *data, size_t len) override {
    for (int i = 0; i < 100 && connected(); i++) {
      if (send(data, len)) return len;
      delay(2);
    }
    return 0;
  }
  int available() override { return xStreamBufferBytesAvailable(received); }
  int read() override {
    uint8_t c;
    return xStreamBufferReceive(received, &c, 1, 0) ? c : -1;
  }
  int peek() override { return -1; }

 private:
  BLECharacteristic *toPc = nullptr;
  StreamBufferHandle_t received = nullptr;
  volatile int link = -1;
  uint32_t lastLinked = 0;

  void onWrite(BLECharacteristic *c, ble_gap_conn_desc *d) override {
    if (d->conn_handle != link) {
      link = d->conn_handle;
      ble_gap_upd_params fast = {};
      fast.itvl_min = fast.itvl_max = 12;  // 15 ms, fast enough to send the voice live
      fast.supervision_timeout = 400;      // 4 seconds
      ble_gap_update_params(link, &fast);
    }
    xStreamBufferSend(received, c->getData(), c->getLength(), 0);
  }
};

#endif
