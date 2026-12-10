#include <SPI.h>
#include <SD.h>
#include <Wire.h>
#include <RTClib.h>
#include <ArduinoJson.h>
#include <math.h>

// --- DEFINISI PIN ---
#define PIN_TRIG     33
#define PIN_ECHO     34
#define PIN_SD_CS     5
#define PIN_BUZZER   25
#define PIN_LED_RED  26
#define PIN_LED_GRN  27
#define PIN_SWITCH   32
#define PIN_RAIN     14

// --- PARAMETER KALIBRASI & RATING CURVE ---
const int TINGGI_SENSOR_CM         = 400;
const float RATING_A               = 450.0;   // Konstanta a (skala debit Sungai Kapuas)
const float RATING_B               = 1.45;    // Konstanta b (eksponen penampang sungai alami)
const float AMBANG_DEBIT_WASPADA   = 1700.0;  // Setara TMA 250 cm (m3/s)
const float AMBANG_DEBIT_SIAGA     = 2765.0;  // Setara TMA 350 cm (m3/s)
const float MM_PER_TIP             = 0.28;
const unsigned long INTERVAL_FAST_MS = 20000;
const unsigned long INTERVAL_SLOW_MS = 30000;
const unsigned long SERIAL_ACK_TIMEOUT_MS = 10000;

RTC_DS1307 rtc;
unsigned long lastRead = 0;
bool sdReady = false;
float batteryPct = 100.0;

volatile uint32_t lastTipMillis = 0;
volatile uint32_t tipIntervalMs = 0;

void IRAM_ATTR onRainTip() {
  uint32_t now = millis();
  uint32_t diff = now - lastTipMillis;
  if (diff > 40) {
    if (lastTipMillis > 0) {
      tipIntervalMs = diff;
    }
    lastTipMillis = now;
  }
}

void setup() {
  Serial.begin(115200);
  pinMode(PIN_TRIG, OUTPUT);
  pinMode(PIN_ECHO, INPUT);
  pinMode(PIN_BUZZER, OUTPUT);
  pinMode(PIN_LED_RED, OUTPUT);
  pinMode(PIN_LED_GRN, OUTPUT);
  pinMode(PIN_SWITCH, INPUT);
  pinMode(PIN_RAIN, INPUT_PULLUP);

  attachInterrupt(digitalPinToInterrupt(PIN_RAIN), onRainTip, FALLING);

  rtc.begin();
  if (SD.begin(PIN_SD_CS)) {
    sdReady = true;
  }
}

String generateUUID() {
  char uuid[37];
  uint32_t r1 = esp_random();
  uint16_t r2 = esp_random() & 0xFFFF;
  uint16_t r3 = (esp_random() & 0x0FFF) | 0x4000;
  uint16_t r4 = (esp_random() & 0x3FFF) | 0x8000;
  uint32_t r5_hi = esp_random() & 0xFFFF;
  uint32_t r5_lo = esp_random();
  sprintf(uuid, "%08x-%04x-%04x-%04x-%04x%08x", r1, r2, r3, r4, r5_hi, r5_lo);
  return String(uuid);
}

int bacaJarakUltrasonik() {
  digitalWrite(PIN_TRIG, LOW);
  delayMicroseconds(2);
  digitalWrite(PIN_TRIG, HIGH);
  delayMicroseconds(10);
  digitalWrite(PIN_TRIG, LOW);
  long durasi = pulseIn(PIN_ECHO, HIGH, 30000);
  return (durasi == 0) ? -1 : (durasi * 0.034 / 2);
}

// Konversi TMA (cm) ke Debit Sungai (m3/s) menggunakan Rating Curve: Q = a * H^b
float hitungDebitM3s(int tmaCm) {
  if (tmaCm <= 0) return 0.0;
  float tinggiMeter = (float)tmaCm / 100.0;
  float debit = RATING_A * pow(tinggiMeter, RATING_B);
  return round(debit * 100.0) / 100.0;
}

void saveToBuffer(const char* filename, String payload) {
  if (!sdReady) return;
  File file = SD.open(filename, FILE_APPEND);
  if (file) {
    file.println(payload);
    file.close();
  }
}

bool sendViaSerialWithAck(String payload) {
  while (Serial.available()) Serial.read();
  Serial.println(payload);

  unsigned long startWait = millis();
  while (millis() - startWait < SERIAL_ACK_TIMEOUT_MS) {
    if (Serial.available()) {
      String reply = Serial.readStringUntil('\n');
      reply.trim();
      if (reply == "ACK") {
        return true;
      }
    }
  }
  return false;
}

void flushBuffer(const char* filename) {
  if (!sdReady || !SD.exists(filename)) return;
  File file = SD.open(filename, FILE_READ);
  if (!file) return;

  bool allSent = true;
  while (file.available()) {
    String line = file.readStringUntil('\n');
    line.trim();
    if (line.length() > 0) {
      if (!sendViaSerialWithAck(line)) {
        allSent = false;
        break;
      }
      delay(150);
    }
  }
  file.close();

  if (allSent) {
    SD.remove(filename);
  }
}

void loop() {
  unsigned long interval =
      (digitalRead(PIN_SWITCH) == HIGH) ? INTERVAL_FAST_MS : INTERVAL_SLOW_MS;

  if (millis() - lastRead >= interval) {
    lastRead = millis();

    int jarakCm = bacaJarakUltrasonik();
    if (jarakCm < 0) return;

    int tmaCm = max(0, TINGGI_SENSOR_CM - jarakCm);
    float debitM3s = hitungDebitM3s(tmaCm);
    bool isAlarm = false;

    if (debitM3s >= AMBANG_DEBIT_SIAGA) {
      isAlarm = true;
      digitalWrite(PIN_LED_RED, HIGH);
      digitalWrite(PIN_LED_GRN, LOW);
      tone(PIN_BUZZER, 1000, 1000);
    } else if (debitM3s >= AMBANG_DEBIT_WASPADA) {
      isAlarm = true;
      digitalWrite(PIN_LED_RED, HIGH);
      digitalWrite(PIN_LED_GRN, LOW);
      tone(PIN_BUZZER, 600, 400);
    } else {
      digitalWrite(PIN_LED_RED, LOW);
      digitalWrite(PIN_LED_GRN, HIGH);
      noTone(PIN_BUZZER);
    }

    // Hitung intensitas curah hujan (mm/jam) responsif sejak tip pertama
    noInterrupts();
    uint32_t intervalMs = tipIntervalMs;
    uint32_t lastTip = lastTipMillis;
    interrupts();

    float rainfall_mm_per_hour = 0.0;
    uint32_t idleMs = millis() - lastTip;

    if (lastTip > 0 && idleMs < 120000) {
      uint32_t effectiveMs = (intervalMs > 0) ? max(intervalMs, idleMs) : max((uint32_t)1000, idleMs);
      rainfall_mm_per_hour = (MM_PER_TIP * 3600000.0) / (float)effectiveMs;
    }
    rainfall_mm_per_hour = round(rainfall_mm_per_hour * 100.0) / 100.0;

    DateTime now = rtc.now();
    char recordedAt[25];
    sprintf(recordedAt, "%04d-%02d-%02dT%02d:%02d:%02dZ",
            now.year(), now.month(), now.day(), now.hour(), now.minute(), now.second());

    batteryPct = max(10.0, batteryPct - 0.05);

    StaticJsonDocument<384> doc;
    doc["msg_id"] = generateUUID();
    doc["node_id"] = "POS-SINTANG-01";
    doc["water_level_cm"] = tmaCm;
    doc["discharge_m3s"] = debitM3s;
    doc["rainfall_mm_per_hour"] = rainfall_mm_per_hour;
    doc["battery_pct"] = round(batteryPct * 100.0) / 100.0;
    doc["local_alarm_triggered"] = isAlarm;
    doc["data_label"] = "SIMULASI";
    doc["recorded_at"] = recordedAt;
    doc["geom"] = "SRID=4326;POINT(111.4981 0.0681)";

    String payload;
    serializeJson(doc, payload);

    if (sendViaSerialWithAck(payload)) {
      flushBuffer("/alarm.txt");
      flushBuffer("/telemetri.txt");
    } else {
      if (isAlarm) {
        saveToBuffer("/alarm.txt", payload);
      } else {
        saveToBuffer("/telemetri.txt", payload);
      }
    }
  }
}
