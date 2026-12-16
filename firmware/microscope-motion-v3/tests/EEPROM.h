#pragma once
#include <cstdint>
#include <cstring>
struct FakeEEPROM {
  uint8_t bytes[1024];
  FakeEEPROM() { memset(bytes, 255, sizeof(bytes)); }
  uint8_t read(int address) { return bytes[address]; }
  void update(int address, uint8_t value) { bytes[address] = value; }
  template<class T> void get(int address, T &value) { memcpy(&value, bytes + address, sizeof(T)); }
  template<class T> void put(int address, const T &value) { memcpy(bytes + address, &value, sizeof(T)); }
};
extern FakeEEPROM EEPROM;
