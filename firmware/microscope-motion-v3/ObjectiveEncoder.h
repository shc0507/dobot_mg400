#pragma once
// Author: Mark
// AS5600 direct I2C; no configuration or OTP writes. Counts are motor rotations.
#include <Wire.h>
#include <EEPROM.h>
#include <math.h>

namespace ObjectiveEncoder {
const int32_t COUNTS_PER_REV = 4096;
const int32_t COUNT_LIMIT = 1000000000L;
const uint32_t SAMPLE_MS = 4;
const uint32_t GAP_MS = 250;
const float MAX_REV_S = 1.0f;
enum Health : uint8_t { Ok, Offline, Magnet, Untrusted };
uint32_t boot = 0, revision = 0, sampledAt = 0, attemptedAt = 0;
int32_t counts = 0;
uint16_t raw = 0;
bool baseline = false, trusted = false, referenced = false, online = false;
bool magnet = false;

void invalidate() {
  if (referenced) { referenced = false; ++revision; }
  trusted = false;
}

// Append boot identities to a small EEPROM journal. Commit marker is written last.
// A reset during a write cannot expose the incomplete boot identity to the host.
void beginBoot() {
  uint8_t newest = 31;
  for (uint8_t slot = 0; slot < 32; ++slot) {
    const int address = slot * 9;
    uint32_t value, inverse;
    EEPROM.get(address, value); EEPROM.get(address + 4, inverse);
    if (EEPROM.read(address + 8) == 0xA5 && value != 0 && value != UINT32_MAX &&
        inverse == ~value && value > boot) { boot = value; newest = slot; }
  }
  if (boot >= UINT32_MAX - 1) { boot = 0; return; }
  ++boot;
  const int address = ((newest + 1) % 32) * 9;
  EEPROM.update(address + 8, 0);
  EEPROM.put(address, boot);
  const uint32_t inverse = ~boot;
  EEPROM.put(address + 4, inverse);
  EEPROM.update(address + 8, 0xA5);
  uint32_t saved, savedInverse;
  EEPROM.get(address, saved); EEPROM.get(address + 4, savedInverse);
  if (saved != boot || savedInverse != inverse || EEPROM.read(address + 8) != 0xA5)
    boot = 0; // Refuse a reference if the persistent identity could not be committed.
}

bool registers(uint8_t address, uint8_t *bytes, uint8_t length) {
  Wire.beginTransmission(0x36); Wire.write(address);
  if (Wire.endTransmission(false) != 0 || Wire.requestFrom(uint8_t(0x36), length) != length)
    return false;
  for (uint8_t i = 0; i < length; ++i) {
    const int value = Wire.read();
    if (value < 0) return false;
    bytes[i] = uint8_t(value);
  }
  return true;
}

bool sample() {
  uint8_t status, angle[2];
  attemptedAt = millis();
  if (!registers(0x0B, &status, 1) || !registers(0x0C, angle, 2)) {
    if (!baseline || uint32_t(millis() - sampledAt) > GAP_MS) {
      online = false; invalidate();
    }
    return false;
  }
  const uint32_t now = millis();
  const uint16_t next = (uint16_t(angle[0] & 15) << 8) | angle[1];
  online = true; magnet = (status & 0x38) == 0x20;
  if (!magnet) { invalidate(); baseline = false; }
  else if (baseline) {
    const uint32_t elapsed = now - sampledAt;
    int32_t delta = int32_t(next) - raw;
    if (delta > 2048) delta -= 4096;
    else if (delta < -2048) delta += 4096;
    // Positive rotation follows DIR HIGH. Set inversion only after commissioning.
#ifdef OBJECTIVE_ENCODER_INVERT
    delta = -delta;
#endif
    if (elapsed > GAP_MS || delta == 2048 || delta == -2048 ||
        (delta > 0 && counts > COUNT_LIMIT - delta) ||
        (delta < 0 && counts < -COUNT_LIMIT - delta)) invalidate();
    else if (trusted) counts += delta;
  }
  raw = next; sampledAt = now; baseline = magnet;
  return magnet;
}

Health health() {
  if (!online) return Offline;
  if (!magnet) return Magnet;
  if (!trusted || uint32_t(millis() - sampledAt) > GAP_MS) return Untrusted;
  return Ok;
}
const __FlashStringHelper *healthName() {
  switch (health()) {
    case Ok: return F("ok");
    case Offline: return F("offline");
    case Magnet: return F("magnet");
    default: return F("untrusted");
  }
}
void begin() {
  beginBoot();
  Wire.begin(); Wire.setClock(400000UL); Wire.setWireTimeout(1000UL, true);
  // Startup tracking is useful evidence, but never establishes a 5x reference.
  trusted = true;
  sample();
}
void update() {
  if (uint32_t(millis() - sampledAt) > GAP_MS) invalidate();
  if (uint32_t(millis() - attemptedAt) >= SAMPLE_MS) sample();
}
bool zero() {
  if (!boot || (!sample() && !sample()) || !online || !magnet) return false;
  counts = 0; trusted = baseline = referenced = true; ++revision;
  return true;
}
}
