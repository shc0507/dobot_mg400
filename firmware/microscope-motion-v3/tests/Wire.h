#pragma once
#include <cstdint>
struct FakeWire {
  uint8_t reg = 0, offset = 0;
  void begin() {}
  void setClock(uint32_t) {}
  void setWireTimeout(uint32_t, bool) {}
  void beginTransmission(uint8_t address);
  void write(uint8_t value) { reg = value; }
  uint8_t endTransmission(bool = true);
  uint8_t requestFrom(uint8_t address, uint8_t length);
  int read();
};
extern FakeWire Wire;
