/**
 * @file esp32_attendance.ino
 * @brief Stage 1.5 — ESP32 Wi-Fi, Backend Health, and Device Authentication Test Firmware.
 *
 * Target Hardware:
 * - ESP32 DevKit V1 (ESP32-WROOM-32)
 * - RC522 / MFRC522 13.56 MHz RFID Reader (SPI: SS=5, RST=4, SCK=18, MISO=19, MOSI=23, 3.3V ONLY)
 * - SSD1306 128x64 I2C OLED Display (SDA=21, SCL=22, Address=0x3C, 3.3V)
 * - 3.3V Active Buzzer Module (Signal=GPIO27, initialized OUTPUT LOW immediately)
 *
 * CRITICAL STAGE 1.5 SAFETY RULE:
 * - Test-only readiness firmware.
 * - Uses ONLY GET /api/health and authenticated GET /api/device/status.
 * - NEVER submits POST /api/scans and NEVER transmits RFID card UIDs to the server.
 * - NEVER prints or displays Wi-Fi passwords, API keys, or authentication headers.
 */

#include <Arduino.h>
#include <WiFi.h>
#include <WiFiClient.h>
#include <HTTPClient.h>
#include <SPI.h>
#include <MFRC522.h>
#include <Wire.h>
#include <Adafruit_GFX.h>
#include <Adafruit_SSD1306.h>

#include "config.h"
#include "secrets.h"

// Global hardware instances
static Adafruit_SSD1306 display(OLED_WIDTH, OLED_HEIGHT, &Wire, OLED_RESET_PIN);
static MFRC522 rfid(RFID_SS_PIN, RFID_RST_PIN);

// System state flags
static bool oledReady = false;
static bool rfidReady = false;
static bool wifiConnected = false;
static bool wifiCredsConfigured = false;
static bool serverReachable = false;
static bool deviceAuthenticated = false;
static bool apiKeyConfigured = false;

static int lastHealthHttpCode = 0;
static int lastAuthHttpCode = 0;
static unsigned long lastReconnectAttemptMs = 0;
static unsigned long lastStatusRefreshMs = 0;

// Forward declarations of the 10 core responsibilities
void initializeHardware();
bool initializeOLED();
bool initializeRFID();
bool connectToWiFi();
bool checkWiFiConnection();
bool checkBackendHealth();
bool authenticateDevice();
void updateOLEDStatus();
void reconnectWiFi();
void printSafeSerialStatus();

// =============================================================================
// INTERNAL SAFE HELPERS (BUZZER, OLED RENDERING, JSON FIELD MATCHING)
// =============================================================================

static void setBuzzerState(bool active) {
    if (BUZZER_ACTIVE_HIGH) {
        digitalWrite(BUZZER_PIN, active ? HIGH : LOW);
    } else {
        digitalWrite(BUZZER_PIN, active ? LOW : HIGH);
    }
}

static void safeShortBeep(uint16_t durationMs) {
    setBuzzerState(true);
    delay(durationMs);
    setBuzzerState(false);
}

static String fitOledLine(const String& text) {
    // 128px width / 6px per char at textSize(1) = max 21 chars
    if (text.length() <= 21) {
        return text;
    }
    return text.substring(0, 21);
}

static void renderOledLines(
    const String& l1,
    const String& l2 = "",
    const String& l3 = "",
    const String& l4 = "",
    const String& l5 = "",
    const String& l6 = ""
) {
    if (!oledReady) {
        return;
    }
    display.clearDisplay();
    display.setTextSize(1);
    display.setTextColor(SSD1306_WHITE);

    const String lines[6] = {l1, l2, l3, l4, l5, l6};
    for (int i = 0; i < 6; ++i) {
        if (lines[i].length() > 0) {
            display.setCursor(0, i * 10);
            display.println(fitOledLine(lines[i]));
        }
    }
    display.display();
}

static String stripJsonWhitespace(const String& raw) {
    String compact;
    compact.reserve(raw.length());
    bool inQuotes = false;
    for (size_t i = 0; i < raw.length(); ++i) {
        char c = raw[i];
        if (c == '"' && (i == 0 || raw[i - 1] != '\\')) {
            inQuotes = !inQuotes;
            compact += c;
        } else if (inQuotes || (c != ' ' && c != '\t' && c != '\r' && c != '\n')) {
            compact += c;
        }
    }
    return compact;
}

static bool jsonHasBoolField(const String& compactJson, const char* key, bool expected) {
    String pattern = String("\"") + key + "\":" + (expected ? "true" : "false");
    return compactJson.indexOf(pattern) >= 0;
}

static bool jsonHasStringField(const String& compactJson, const char* key, const char* expected) {
    String pattern = String("\"") + key + "\":\"" + expected + "\"";
    return compactJson.indexOf(pattern) >= 0;
}

static bool isWifiConfigured() {
    String ssid = String(WIFI_SSID);
    ssid.trim();
    return ssid.length() > 0 && ssid != "YOUR_WIFI_SSID";
}

static bool isDeviceKeyConfigured() {
    String key = String(DEVICE_API_KEY);
    key.trim();
    return key.length() >= 32 && key != "REPLACE_WITH_DEVICE_API_KEY_FROM_ENV";
}

// =============================================================================
// 1. HARDWARE INITIALIZATION
// =============================================================================

void initializeHardware() {
    // Initialize GPIO27 OUTPUT LOW immediately to guarantee silent buzzer at boot
    pinMode(BUZZER_PIN, OUTPUT);
    setBuzzerState(false);

    Serial.begin(SERIAL_BAUD_RATE);
    delay(300);

    Serial.println();
    Serial.println("========================================");
    Serial.println("SMART ATTENDANCE ESP32");
    Serial.println("Stage: " + String(FIRMWARE_STAGE));
    Serial.println("Device ID: " + String(DEVICE_ID));
    Serial.println("========================================");
    Serial.println("Hardware initialization...");

    oledReady = initializeOLED();
    if (oledReady) {
        Serial.println("OLED initialized.");
        renderOledLines("SMART ATTENDANCE", "Initializing...", "Hardware startup");
        safeShortBeep(STARTUP_BEEP_MS);
        delay(800);
    } else {
        Serial.println("OLED INIT FAILED: Check I2C SDA=GPIO21 SCL=GPIO22 addr=0x3C.");
    }

    rfidReady = initializeRFID();
    if (rfidReady) {
        Serial.println("RFID initialized.");
    } else {
        Serial.println("RFID INIT FAILED: Check RC522 SPI wiring & 3.3V power.");
        if (oledReady) {
            renderOledLines("SMART ATTENDANCE", "RFID INIT FAILED", "Check RC522 wiring", "3.3V & SPI pins");
            delay(1500);
        }
    }
}

// =============================================================================
// 2. OLED INITIALIZATION
// =============================================================================

bool initializeOLED() {
    Wire.begin(OLED_SDA_PIN, OLED_SCL_PIN);
    if (!display.begin(SSD1306_SWITCHCAPVCC, OLED_I2C_ADDRESS)) {
        return false;
    }
    display.clearDisplay();
    display.display();
    return true;
}

// =============================================================================
// 3. RFID INITIALIZATION
// =============================================================================

bool initializeRFID() {
    SPI.begin(RFID_SCK_PIN, RFID_MISO_PIN, RFID_MOSI_PIN, RFID_SS_PIN);
    rfid.PCD_Init();
    delay(50);

    // Verify RC522 responds on SPI bus (0x00 or 0xFF indicates missing/faulty reader)
    byte version = rfid.PCD_ReadRegister(MFRC522::VersionReg);
    if (version == 0x00 || version == 0xFF) {
        return false;
    }
    return true;
}

// =============================================================================
// 4. WI-FI CONNECTION
// =============================================================================

bool connectToWiFi() {
    wifiCredsConfigured = isWifiConfigured();
    if (!wifiCredsConfigured) {
        wifiConnected = false;
        Serial.println("WIFI FAILED: WIFI_SSID is still placeholder in secrets.h.");
        renderOledLines("SMART ATTENDANCE", "WIFI FAILED", "Configure SSID in", "secrets.h");
        return false;
    }

    WiFi.mode(WIFI_STA);
    WiFi.disconnect(false);
    delay(100);

    Serial.println("Connecting to Wi-Fi SSID: " + String(WIFI_SSID));
    renderOledLines("SMART ATTENDANCE", "Connecting WiFi...", "Please wait");

    WiFi.begin(WIFI_SSID, WIFI_PASSWORD);

    const unsigned long startMs = millis();
    while (WiFi.status() != WL_CONNECTED && (millis() - startMs) < WIFI_CONNECT_TIMEOUT_MS) {
        delay(250);
    }

    wifiConnected = (WiFi.status() == WL_CONNECTED);
    if (wifiConnected) {
        Serial.println("WiFi connected.");
        Serial.println("ESP32 IP: " + WiFi.localIP().toString());
        renderOledLines(
            "SMART ATTENDANCE",
            "WiFi Connected",
            "IP: " + WiFi.localIP().toString()
        );
        delay(1200);
    } else {
        Serial.println("WIFI FAILED: Connection timed out (2.4 GHz Wi-Fi required).");
        renderOledLines("SMART ATTENDANCE", "WIFI FAILED", "Check 2.4GHz SSID", "and password");
        delay(1500);
    }

    return wifiConnected;
}

// =============================================================================
// 5. WI-FI CONNECTIVITY CHECK
// =============================================================================

bool checkWiFiConnection() {
    wifiConnected = (WiFi.status() == WL_CONNECTED);
    return wifiConnected;
}

// =============================================================================
// 6. BACKEND HEALTH CHECK (GET /api/health)
// =============================================================================

bool checkBackendHealth() {
    serverReachable = false;
    lastHealthHttpCode = 0;

    if (!checkWiFiConnection()) {
        return false;
    }

    renderOledLines("SMART ATTENDANCE", "Checking Server...", String(BACKEND_HOST));

    WiFiClient client;
    HTTPClient http;
    String url = String("http://") + BACKEND_HOST + ":" + String(BACKEND_PORT) + BACKEND_HEALTH_PATH;

    if (!http.begin(client, url)) {
        Serial.println("Backend health check: FAIL (HTTPClient begin failed).");
        return false;
    }

    http.setTimeout(HTTP_TIMEOUT_MS);
    http.addHeader("Accept", "application/json");

    int httpCode = http.GET();
    lastHealthHttpCode = httpCode;

    if (httpCode <= 0) {
        Serial.println("Backend health check: FAIL (network error: " + http.errorToString(httpCode) + ").");
        http.end();
        return false;
    }

    String payload = http.getString();
    http.end();

    String compact = stripJsonWhitespace(payload);
    bool validJson = compact.startsWith("{")
                     && jsonHasBoolField(compact, "success", true)
                     && jsonHasStringField(compact, "database", "connected");

    if (httpCode == 200 && validJson) {
        serverReachable = true;
        Serial.println("Backend health check: PASS.");
        return true;
    }

    Serial.println("Backend health check: FAIL (HTTP " + String(httpCode) + ").");
    return false;
}

// =============================================================================
// 7. DEVICE AUTHENTICATION CHECK (GET /api/device/status)
// =============================================================================

bool authenticateDevice() {
    deviceAuthenticated = false;
    lastAuthHttpCode = 0;
    apiKeyConfigured = isDeviceKeyConfigured();

    if (!apiKeyConfigured) {
        Serial.println("Device authentication: FAIL (DEVICE_API_KEY missing/placeholder in secrets.h).");
        return false;
    }

    if (!checkWiFiConnection() || !serverReachable) {
        return false;
    }

    renderOledLines("SMART ATTENDANCE", "Device Auth...", "Verifying identity");

    WiFiClient client;
    HTTPClient http;
    String url = String("http://") + BACKEND_HOST + ":" + String(BACKEND_PORT) + BACKEND_STATUS_PATH;

    if (!http.begin(client, url)) {
        Serial.println("Device authentication: FAIL (HTTPClient begin failed).");
        return false;
    }

    http.setTimeout(HTTP_TIMEOUT_MS);
    http.addHeader("Accept", "application/json");
    http.addHeader("X-Device-Id", DEVICE_ID);
    http.addHeader("X-API-Key", DEVICE_API_KEY);

    int httpCode = http.GET();
    lastAuthHttpCode = httpCode;

    if (httpCode <= 0) {
        Serial.println("Device authentication: FAIL (network error: " + http.errorToString(httpCode) + ").");
        http.end();
        return false;
    }

    String payload = http.getString();
    http.end();

    String compact = stripJsonWhitespace(payload);
    bool verified = (httpCode == 200)
                    && jsonHasBoolField(compact, "success", true)
                    && jsonHasBoolField(compact, "authenticated", true)
                    && jsonHasStringField(compact, "device_id", DEVICE_ID);

    if (verified) {
        deviceAuthenticated = true;
        Serial.println("Device authentication: PASS.");
        return true;
    }

    if (httpCode == 401) {
        Serial.println("Device authentication: FAIL (HTTP 401 Unauthorized - verify DEVICE_API_KEY).");
    } else if (httpCode == 429) {
        Serial.println("Device authentication: FAIL (HTTP 429 Rate Limited - wait before retry).");
    } else {
        Serial.println("Device authentication: FAIL (HTTP " + String(httpCode) + ").");
    }
    return false;
}

// =============================================================================
// 8. OLED STATUS SCREEN RENDERER
// =============================================================================

void updateOLEDStatus() {
    if (!oledReady) {
        return;
    }

    if (!wifiConnected) {
        renderOledLines(
            "SMART ATTENDANCE",
            "WIFI FAILED",
            wifiCredsConfigured ? "Retrying WiFi..." : "Set secrets.h WiFi",
            rfidReady ? "RFID: READY" : "RFID: INIT FAILED"
        );
        return;
    }

    if (!serverReachable) {
        renderOledLines(
            "SMART ATTENDANCE",
            "SERVER UNREACHABLE",
            String("Host: ") + BACKEND_HOST,
            String("Port: ") + String(BACKEND_PORT),
            "Check Flask & FW"
        );
        return;
    }

    if (!deviceAuthenticated) {
        renderOledLines(
            "SMART ATTENDANCE",
            "DEVICE AUTH FAILED",
            apiKeyConfigured ? ("HTTP: " + String(lastAuthHttpCode)) : "Key not configured",
            "Check DEVICE_API_KEY"
        );
        return;
    }

    if (!rfidReady) {
        renderOledLines(
            "SMART ATTENDANCE",
            "RFID INIT FAILED",
            "WiFi:   CONNECTED",
            "Server: CONNECTED",
            "Device: VERIFIED",
            "Check RC522 wiring"
        );
        return;
    }

    // Screen 6 — Full System Online
    renderOledLines(
        "SMART ATTENDANCE",
        "SYSTEM ONLINE",
        "WiFi:   CONNECTED",
        "Server: CONNECTED",
        "Device: VERIFIED",
        "RFID:   READY"
    );
}

// =============================================================================
// 9. NON-BLOCKING / BOUNDED WI-FI RECONNECTION
// =============================================================================

void reconnectWiFi() {
    unsigned long now = millis();
    if ((now - lastReconnectAttemptMs) < WIFI_RECONNECT_INTERVAL_MS) {
        return;
    }
    lastReconnectAttemptMs = now;

    Serial.println("Wi-Fi disconnected. Attempting safe reconnection...");
    if (connectToWiFi()) {
        if (checkBackendHealth()) {
            authenticateDevice();
        }
    }
    updateOLEDStatus();
    printSafeSerialStatus();
}

// =============================================================================
// 10. SAFE SERIAL DIAGNOSTIC OUTPUT
// =============================================================================

void printSafeSerialStatus() {
    Serial.println("----------------------------------------");
    Serial.println("SMART ATTENDANCE ESP32 STATUS");
    Serial.println("Device ID:   " + String(DEVICE_ID));
    Serial.println("OLED:        " + String(oledReady ? "READY" : "OLED INIT FAILED"));
    Serial.println("RFID:        " + String(rfidReady ? "READY" : "RFID INIT FAILED"));
    Serial.println("WiFi:        " + String(wifiConnected ? "CONNECTED" : "WIFI FAILED"));
    if (wifiConnected) {
        Serial.println("ESP32 IP:    " + WiFi.localIP().toString());
        Serial.println("RSSI:        " + String(WiFi.RSSI()) + " dBm");
    }
    Serial.println("Server:      " + String(serverReachable ? "CONNECTED" : "SERVER UNREACHABLE")
                   + " (" + String(BACKEND_HOST) + ":" + String(BACKEND_PORT) + ")");
    Serial.println("Device Auth: " + String(deviceAuthenticated ? "VERIFIED" : "FAILED"));
    if (wifiConnected && serverReachable && deviceAuthenticated && rfidReady) {
        Serial.println("System ready.");
    }
    Serial.println("----------------------------------------");
}

// =============================================================================
// LOCAL TEST-ONLY RFID CARD DETECTION (NEVER CALLS POST /api/scans)
// =============================================================================

static void handleLocalTestCardDetection() {
    if (!rfidReady) {
        return;
    }

    if (!rfid.PICC_IsNewCardPresent() || !rfid.PICC_ReadCardSerial()) {
        return;
    }

    // Immediately halt PICC; do NOT read/transmit UID to attendance endpoint
    rfid.PICC_HaltA();
    rfid.PCD_StopCrypto1();

    Serial.println("CARD DETECTED (TEST MODE ONLY - NO ATTENDANCE SENT)");
    renderOledLines(
        "CARD DETECTED",
        "TEST MODE ONLY",
        "NO ATTENDANCE SENT"
    );
    safeShortBeep(STARTUP_BEEP_MS);
    delay(CARD_NOTICE_DURATION_MS);
    updateOLEDStatus();
}

// =============================================================================
// ARDUINO SETUP & LOOP
// =============================================================================

void setup() {
    initializeHardware();

    if (connectToWiFi()) {
        if (checkBackendHealth()) {
            authenticateDevice();
        } else {
            Serial.println("SERVER UNREACHABLE: Cannot verify device auth.");
        }
    }

    updateOLEDStatus();
    printSafeSerialStatus();
    lastStatusRefreshMs = millis();
    lastReconnectAttemptMs = millis();
}

void loop() {
    // Ensure buzzer always stays silent in idle loop
    setBuzzerState(false);

    if (!checkWiFiConnection()) {
        serverReachable = false;
        deviceAuthenticated = false;
        reconnectWiFi();
    } else if ((millis() - lastStatusRefreshMs) >= STATUS_REFRESH_INTERVAL_MS) {
        lastStatusRefreshMs = millis();
        bool prevServer = serverReachable;
        bool prevAuth = deviceAuthenticated;

        if (checkBackendHealth()) {
            authenticateDevice();
        } else {
            deviceAuthenticated = false;
        }

        if (prevServer != serverReachable || prevAuth != deviceAuthenticated) {
            updateOLEDStatus();
            printSafeSerialStatus();
        }
    }

    handleLocalTestCardDetection();
    delay(50);
}
