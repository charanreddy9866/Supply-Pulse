/*
 * SupplyPulse smart bin — ESP32 + HX711 load cell -> MQTT
 *
 * Hardware
 *   ESP32 dev board, HX711 amplifier, 4-wire load cell (e.g. 20 kg bar or 4x 50 kg half-bridges)
 *   HX711 DT -> GPIO 16, SCK -> GPIO 4, VCC -> 3.3V, GND -> GND
 *
 * Libraries (Arduino Library Manager)
 *   "HX711" by Bogdan Necula, "PubSubClient" by Nick O'Leary, "ArduinoJson" by Benoit Blanchon
 *
 * Setup
 *   1. Copy secrets.h.example to secrets.h and fill in Wi-Fi / broker / BIN_ID.
 *   2. Calibrate: flash with CALIBRATION_MODE 1, place a known weight, read the factor
 *      from the serial monitor, put it in CALIBRATION_FACTOR, flash again with 0.
 *
 * The bin reports raw grams. Tare and unit weight live server-side (bins / items tables),
 * so one firmware build works for any item.
 */

#include <WiFi.h>
#include <PubSubClient.h>
#include <ArduinoJson.h>
#include "HX711.h"
#include "secrets.h"

#define CALIBRATION_MODE 0
#define HX711_DT 16
#define HX711_SCK 4
#define CALIBRATION_FACTOR 21.7f   // raw units per gram, from calibration
#define PUBLISH_INTERVAL_MS 2000
#define SAMPLES_PER_READING 5      // HX711 averages these on-chip

HX711 scale;
WiFiClient wifi;
PubSubClient mqtt(wifi);
char topic[96];
unsigned long lastPublish = 0;

void connectWifi() {
  WiFi.mode(WIFI_STA);
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
  Serial.print("WiFi");
  while (WiFi.status() != WL_CONNECTED) {
    delay(500);
    Serial.print(".");
  }
  Serial.printf(" connected, IP %s\n", WiFi.localIP().toString().c_str());
}

void connectMqtt() {
  while (!mqtt.connected()) {
    Serial.print("MQTT...");
    String clientId = String("smartbin-") + BIN_ID;
    if (mqtt.connect(clientId.c_str(), MQTT_USER, MQTT_PASSWORD)) {
      Serial.println(" connected");
    } else {
      Serial.printf(" failed (rc=%d), retrying in 3s\n", mqtt.state());
      delay(3000);
    }
  }
}

void setup() {
  Serial.begin(115200);
  scale.begin(HX711_DT, HX711_SCK);
#if CALIBRATION_MODE
  scale.set_scale();
  scale.tare();
  Serial.println("Calibration: remove all weight, then place a known weight (grams) on the bin.");
#else
  scale.set_scale(CALIBRATION_FACTOR);
  // No tare on boot: the bin may already hold items. The server subtracts tare_g.
  connectWifi();
  mqtt.setServer(MQTT_HOST, MQTT_PORT);
  snprintf(topic, sizeof(topic), "supplypulse/bins/%s/reading", BIN_ID);
#endif
}

void loop() {
#if CALIBRATION_MODE
  if (scale.is_ready()) {
    Serial.printf("raw average: %.1f  (factor = raw / known_grams)\n", scale.get_value(10));
  }
  delay(1000);
#else
  if (WiFi.status() != WL_CONNECTED) connectWifi();
  if (!mqtt.connected()) connectMqtt();
  mqtt.loop();

  if (millis() - lastPublish >= PUBLISH_INTERVAL_MS && scale.is_ready()) {
    lastPublish = millis();
    float grams = scale.get_units(SAMPLES_PER_READING) + BIN_OFFSET_G;

    StaticJsonDocument<128> doc;
    doc["bin_id"] = BIN_ID;
    doc["weight_g"] = grams;
    doc["uptime_ms"] = millis();
    char payload[128];
    size_t n = serializeJson(doc, payload);
    mqtt.publish(topic, payload, n);
    Serial.printf("%s %s\n", topic, payload);
  }
#endif
}
