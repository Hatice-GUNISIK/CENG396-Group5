#ifdef ARDUINO
#include <Arduino.h>
#include <Wire.h>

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

    Serial.println("1) pull-up check on the default pins");
    pullupCheck(21, "SDA");
    pullupCheck(22, "SCL");

    Serial.println("2) full address scan on the default pins (SDA=21, SCL=22)");
    if (scanPins(21, 22, 1, 126) == 0) Serial.println("  nothing answered");

    Serial.println("3) looking for 0x68 / 0x69 on every pin pair, both orders");
    int hits = 0;
    for (int i = 0; i < kNumPins; ++i)
        for (int j = 0; j < kNumPins; ++j)
            if (i != j) hits += scanPins(kPins[i], kPins[j], 0x68, 0x69);
    if (hits == 0) Serial.println("  nothing at 0x68 or 0x69 on any pin pair");

    Serial.println("4) repeating on the default pins every 2 s (wiggle the wires and watch)");
}

void loop() {
    delay(2000);
    int n = scanPins(21, 22, 0x68, 0x69);
    Serial.printf("[%lu s] default pins: %s\n", millis() / 1000, n ? "SENSOR ANSWERS" : "nothing");
}
#endif