#pragma once
// Author: Mark
#include "ObjectiveEncoder.h"

namespace ObjectiveControl {
enum Fault : uint8_t { None, Encoder, MagnetFault, Stall, Direction, Timeout, PositionRange };
Fault fault = None;
bool active = false, gotoCommand = false, settling = false;
int32_t target = 0, origin = 0, progress = 0, progressPulses = 0;
uint32_t started = 0, deadline = 0, progressedAt = 0, controlAt = 0, settledAt = 0;
float rate = 0;

const __FlashStringHelper *faultName() {
  switch (fault) {
    case Encoder: return F("encoder");
    case MagnetFault: return F("magnet");
    case Stall: return F("stall");
    case Direction: return F("direction");
    case Timeout: return F("timeout");
    case PositionRange: return F("position_range");
    default: return F("none");
  }
}
void cancel() {
  ATOMIC_BLOCK(ATOMIC_RESTORESTATE) {
    stopMotorState(objective);
    objectiveClosedLoop = false; objectiveFeedbackExpired = false;
    objectivePulseRangeFault = false;
  }
  active = settling = false; rate = 0;
}
void fail(Fault value) {
  const bool report = active;
  cancel(); fault = value; ObjectiveEncoder::invalidate();
  if (report) {
    Serial.print(F("ERR OBJ "));
    switch (value) {
      case MagnetFault: Serial.println(F("MAGNET")); break;
      case Stall: Serial.println(F("STALL")); break;
      case Direction: Serial.println(F("DIRECTION")); break;
      case Timeout: Serial.println(F("TIMEOUT")); break;
      case PositionRange: Serial.println(F("POSITION_RANGE")); break;
      default: Serial.println(F("ENCODER")); break;
    }
  }
}
float pulsesPerRev() { return 200.0f * currentMicrostep; }
int32_t tolerance() { return int32_t(ceilf(2048.0f / pulsesPerRev() + 2.0f)); }
bool zero() {
  if (objective.enabled || focus.enabled || objective.moving || focus.moving || active) {
    Serial.println(F("ERR OBJ ZERO RELEASE_MOTORS")); return false;
  }
  if (!ObjectiveEncoder::zero()) { Serial.println(F("ERR OBJ ENCODER")); return false; }
  cancel(); fault = None; target = 0;
  ATOMIC_BLOCK(ATOMIC_RESTORESTATE) { objective.pulsePosition = 0; }
  Serial.println(F("OK OBJ ZERO")); return true;
}
bool start(int32_t destination, bool absolute) {
  if (!objective.enabled || objective.sleeping) {
    Serial.println(F("ERR OBJ DISABLED")); return false;
  }
  if (active || objective.moving || objective.donePending) {
    Serial.println(F("ERR OBJ BUSY")); return false;
  }
  if (!ObjectiveEncoder::referenced || fault != None) {
    Serial.println(F("ERR OBJ NOT_REFERENCED")); return false;
  }
  if ((!ObjectiveEncoder::sample() && !ObjectiveEncoder::sample()) ||
      ObjectiveEncoder::health() != ObjectiveEncoder::Ok) {
    Serial.println(F("ERR OBJ ENCODER")); return false;
  }
  const float speed = fminf(ObjectiveEncoder::MAX_REV_S, objective.speedSps / pulsesPerRev());
  const float seconds = fabsf(float(destination - ObjectiveEncoder::counts)) / 4096.0f / speed;
  const float timeout = seconds * 2000.0f + 10000.0f;
  if (timeout > 2147480000.0f) { Serial.println(F("ERR OBJ TARGET_RANGE")); return false; }
  target = destination; origin = progress = ObjectiveEncoder::counts;
  started = progressedAt = controlAt = millis(); deadline = uint32_t(timeout);
  active = true; gotoCommand = absolute; settling = false; rate = 0;
  ATOMIC_BLOCK(ATOMIC_RESTORESTATE) {
    progressPulses = objective.pulsePosition;
    objectiveClosedLoop = true; objectiveFeedbackExpired = false; objectiveFeedbackTicks = 0;
    objective.velocitySps = 0; objective.phase = 0;
    objective.donePending = false; objective.moving = true;
    objective.lastActivityMs = millis();
  }
  return true;
}
// Decimal input is converted without AVR float rounding. 10^13 / 4096 is an
// integer, and half a count is exact at 13 decimal places. Lower digits cannot
// change nearest-count rounding. Result: 0 syntax, 1 valid, 2 outside count range.
uint8_t parseTarget(const char *text, int32_t &destination) {
  bool negative = false;
  if (*text == '+' || *text == '-') { negative = *text == '-'; ++text; }
  const char *mantissa = text;
  int16_t before = 0, digits = 0, exponent = 0;
  bool point = false;
  while ((*text >= '0' && *text <= '9') || *text == '.') {
    if (*text == '.') { if (point) return 0; point = true; }
    else { ++digits; if (!point) ++before; }
    ++text;
  }
  const char *mantissaEnd = text;
  if (!digits) return 0;
  if (*text == 'e' || *text == 'E') {
    ++text; bool negativeExponent = false;
    if (*text == '+' || *text == '-') { negativeExponent = *text == '-'; ++text; }
    if (*text < '0' || *text > '9') return 0;
    while (*text >= '0' && *text <= '9') {
      exponent = exponent < 1000 ? int16_t(exponent * 10 + *text - '0') : 1000;
      if (exponent > 1000) exponent = 1000;
      ++text;
    }
    if (negativeExponent) exponent = -exponent;
  }
  if (*text) return 0;
  const uint64_t countUnit = 2441406250ULL; // 10^13 / 4096.
  const uint64_t maximum = uint64_t(ObjectiveEncoder::COUNT_LIMIT) * countUnit;
  uint64_t scaled = 0;
  int16_t index = 0;
  for (const char *cursor = mantissa; cursor != mantissaEnd; ++cursor) {
    if (*cursor == '.') continue;
    const uint8_t digit = *cursor - '0';
    const int16_t power = before + exponent - index++ - 1;
    if (!digit || power < -13) continue;
    if (power > 5) return 2;
    uint64_t term = digit;
    for (int16_t place = 0; place < power + 13; ++place) term *= 10;
    if (term > maximum || scaled > maximum - term) return 2;
    scaled += term;
  }
  const int32_t magnitude = int32_t((scaled + countUnit / 2) / countUnit);
  destination = negative ? -magnitude : magnitude;
  return 1;
}
bool goTo(int32_t destination) {
  if (!start(destination, true)) return false;
  Serial.print(F("OK OBJ GOTO COUNTS ")); Serial.println(destination); return true;
}
bool move(int32_t pulses) {
  const float delta = pulses * (4096.0f / pulsesPerRev());
  if (fabsf(delta) > ObjectiveEncoder::COUNT_LIMIT ||
      fabsf(ObjectiveEncoder::counts + delta) > ObjectiveEncoder::COUNT_LIMIT) {
    Serial.println(F("ERR OBJ TARGET_RANGE")); return false;
  }
  if (!start(ObjectiveEncoder::counts + int32_t(lroundf(delta)), false)) return false;
  Serial.print(F("OK OBJ MOVE ")); Serial.println(pulses); return true;
}
void update() {
  ObjectiveEncoder::update();
  if (ObjectiveEncoder::health() != ObjectiveEncoder::Ok) {
    if (active || ObjectiveEncoder::referenced)
      fail(ObjectiveEncoder::health() == ObjectiveEncoder::Magnet ? MagnetFault : Encoder);
    return;
  }
  if (!active) return;
  if (objectivePulseRangeFault) { fail(PositionRange); return; }
  if (objectiveFeedbackExpired) { fail(Encoder); return; }
  const uint32_t sampled = ObjectiveEncoder::sampledAt;
  if (sampled == controlAt) return;
  const float dt = uint32_t(sampled - controlAt) * 0.001f;
  controlAt = sampled;
  const uint32_t now = millis();
  ATOMIC_BLOCK(ATOMIC_RESTORESTATE) {
    objectiveFeedbackTicks = uint16_t(uint32_t(now - sampled) * (TIMER_HZ / 1000));
  }
  if (uint32_t(now - started) > deadline) { fail(Timeout); return; }
  const int32_t measured = ObjectiveEncoder::counts;
  const int32_t error = target - measured;
  const int32_t acceptable = tolerance();
  const int8_t intended = target >= origin ? 1 : -1;
  // The first wake can move up to 2 full steps before the field catches the shaft.
  if (intended * (measured - origin) < -64) { fail(Direction); return; }
  int32_t pulses;
  ATOMIC_BLOCK(ATOMIC_RESTORESTATE) { pulses = objective.pulsePosition; }
  const int32_t attempts = pulses - progressPulses;
  const int32_t travel = measured - progress;
  if (!attempts || (attempts > 0 ? travel : -travel) >= 5) {
    progress = measured; progressPulses = pulses; progressedAt = now;
  } else if (labs(attempts) >= fmaxf(8.0f, pulsesPerRev() * 0.05f) &&
             uint32_t(now - progressedAt) >= 3000UL) { fail(Stall); return; }
  if (labs(error) <= acceptable) {
    ATOMIC_BLOCK(ATOMIC_RESTORESTATE) { objective.velocitySps = 0; objective.remainingSteps = 0; }
    rate = 0;
    if (!settling) { settling = true; settledAt = now; }
    else if (uint32_t(now - settledAt) >= 150UL) {
      const bool wasGoto = gotoCommand;
      cancel();
      Serial.print(wasGoto ? F("DONE OBJ COUNTS ") : F("DONE OBJ POS "));
      Serial.println(wasGoto ? measured : pulses);
    }
    return;
  }
  settling = false;
  const float ppr = pulsesPerRev();
  const float acceleration = ACCELERATION_SPS2 / ppr;
  const float distance = fabsf(float(error)) / 4096.0f;
  float desired = fminf(ObjectiveEncoder::MAX_REV_S, objective.speedSps / ppr);
  desired = fminf(desired, fminf(sqrtf(2 * acceleration * distance), 6.0f * distance));
  if (error < 0) desired = -desired;
  const float change = acceleration * dt;
  rate += fmaxf(-change, fminf(change, desired - rate));
  const uint16_t pulseRate = uint16_t(fminf(10000.0f, fabsf(rate) * ppr) + 0.5f);
  ATOMIC_BLOCK(ATOMIC_RESTORESTATE) {
    objective.directionPositive = rate >= 0;
    digitalWrite(objective.dirPin, objective.directionPositive ? HIGH : LOW);
    objective.velocitySps = pulseRate;
    objective.remainingSteps = uint32_t(fabsf(float(error)) * ppr / 4096.0f);
  }
}
void printStatus() {
  Serial.print(F("OBJ_REF: boot=")); Serial.print(ObjectiveEncoder::boot);
  Serial.print(F(" revision=")); Serial.print(ObjectiveEncoder::revision);
  Serial.print(F(" referenced=")); Serial.print(ObjectiveEncoder::referenced ? 1 : 0);
  Serial.print(F(" counts=")); Serial.print(ObjectiveEncoder::counts);
  Serial.print(F(" rotations=")); Serial.print(ObjectiveEncoder::counts / 4096.0f, 6);
  Serial.print(F(" target_counts=")); Serial.print(target);
  Serial.print(F(" raw=")); Serial.print(ObjectiveEncoder::raw);
  Serial.print(F(" encoder=")); Serial.print(ObjectiveEncoder::healthName());
  Serial.print(F(" age_ms=")); Serial.print(uint32_t(millis() - ObjectiveEncoder::sampledAt));
  Serial.print(F(" fault=")); Serial.print(faultName());
  Serial.print(F(" tolerance_counts=")); Serial.println(tolerance());
}
}
