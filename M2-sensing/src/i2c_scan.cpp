#ifdef ARDUINO
#include <Arduino.h>
#include <Wire.h>

// The two buses the firmware uses (see main.cpp): BASE on Wire, FLOOR_3 on Wire1.
struct BusPins { int sda, scl; const char* name; };
static const BusPins kBuses[] = {{21, 22, "bus 1 (BASE)"}, {25, 26, "bus 2 (FLOOR_3)"}};
static const int kNumBuses = sizeof(kBuses) / sizeof(kBuses[0]);

// Pins that are safe to use for I2C on an ESP32 dev board (no flash, boot-strapping or input-only pins).
static const int kPins[] = {4, 5, 13, 14, 16, 17, 18, 19, 21, 22, 23, 25, 26, 27, 32, 33};
static const int kNumPins = sizeof(kPins) / sizeof(kPins[0]);

// Starts the bus on the given pins and reports every address in [first, last] that answers.
static int scanPins(int sda, int scl, uint8_t first, uint8_t last) {
    Wire.end();
    Wire.begin(sda, scl);
    Wire.setClock(100000);       // slow and forgiving
    Wire.setTimeOut(5);
    int found = 0;
    for (uint8_t a = first; a <= last; ++a) {
        Wire.beginTransmission(a);
        if (Wire.endTransmission() == 0) {
            Serial.printf("  SDA=GPIO%d SCL=GPIO%d: device answers at 0x%02X\n", sda, scl, a);
            ++found;
        }
    }
    return found;
}

// With the internal pull-down on, a pin only reads HIGH if something external pulls it up,
// which is what the sensor module's pull-up resistors do when the wire really reaches them.
static void pullupCheck(int pin, const char* name) {
    pinMode(pin, INPUT_PULLDOWN);
    delay(5);
    Serial.printf("  %s (GPIO%d): %s\n", name, pin,
                  digitalRead(pin) ? "HIGH - an external pull-up is present"
                                   : "LOW - no external pull-up seen");
}

void setup() {
    Serial.begin(115200);
    delay(1500);
    Serial.println("\n=== I2C scanner ===");

    Serial.println("1) pull-up check on the firmware's pins");
    for (int b = 0; b < kNumBuses; ++b) {
        Serial.printf(" %s\n", kBuses[b].name);
        pullupCheck(kBuses[b].sda, "SDA");
        pullupCheck(kBuses[b].scl, "SCL");
    }

    Serial.println("2) full address scan on the firmware's pins");
    for (int b = 0; b < kNumBuses; ++b) {
        Serial.printf(" %s (SDA=%d, SCL=%d)\n", kBuses[b].name, kBuses[b].sda, kBuses[b].scl);
        if (scanPins(kBuses[b].sda, kBuses[b].scl, 1, 126) == 0) Serial.println("  nothing answered");
    }

    Serial.println("3) looking for 0x68 / 0x69 on every pin pair, both orders");
    int hits = 0;
    for (int i = 0; i < kNumPins; ++i)
        for (int j = 0; j < kNumPins; ++j)
            if (i != j) hits += scanPins(kPins[i], kPins[j], 0x68, 0x69);
    if (hits == 0) Serial.println("  nothing at 0x68 or 0x69 on any pin pair");

    Serial.println("4) repeating on the firmware's pins every 2 s (wiggle the wires and watch)");
}

void loop() {
    delay(2000);
    for (int b = 0; b < kNumBuses; ++b) {
        int n = scanPins(kBuses[b].sda, kBuses[b].scl, 0x68, 0x69);
        Serial.printf("[%lu s] %s: %s\n", millis() / 1000, kBuses[b].name, n ? "SENSOR ANSWERS" : "nothing");
    }
}
#endif