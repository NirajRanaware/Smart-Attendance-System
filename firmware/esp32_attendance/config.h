/**
 * @file config.h
 * @brief Non-secret hardware, network, and endpoint configuration for Stage 1.5
 *        ESP32 Smart Attendance firmware (test-only connectivity & auth check).
 */

#ifndef CONFIG_H
#define CONFIG_H

// =============================================================================
// 1. BACKEND SERVER CONFIGURATION (Easy single-place LAN IP update)
// =============================================================================
// Current laptop Wi-Fi IPv4 address (may change across DHCP leases).
// Update this value if your laptop's local IPv4 changes.
#define BACKEND_HOST               "192.168.1.4"
#define BACKEND_PORT               5000
#define BACKEND_HEALTH_PATH        "/api/health"
#define BACKEND_STATUS_PATH        "/api/device/status"

// =============================================================================
// 2. REGISTERED HARDWARE DEVICE IDENTITY
// =============================================================================
#define DEVICE_ID                  "ESP32_ATTENDANCE_01"
#define FIRMWARE_STAGE             "Stage 1.5 (Test-Only Readiness)"

// =============================================================================
// 3. HARDWARE GPIO ASSIGNMENTS (ESP32 DevKit V1 / ESP32-WROOM-32)
// =============================================================================
// RC522 RFID Reader (Hardware VSPI, 3.3V ONLY - NEVER connect to 5V)
#define RFID_SS_PIN                5
#define RFID_RST_PIN               4
#define RFID_SCK_PIN               18
#define RFID_MISO_PIN              19
#define RFID_MOSI_PIN              23

// SSD1306 128x64 OLED Display (Hardware I2C, 3.3V)
#define OLED_SDA_PIN               21
#define OLED_SCL_PIN               22
#define OLED_I2C_ADDRESS           0x3C
#define OLED_WIDTH                 128
#define OLED_HEIGHT                64
#define OLED_RESET_PIN             -1

// 3.3V Active Buzzer Module (Initialize OUTPUT + LOW immediately at boot)
#define BUZZER_PIN                 27
#define BUZZER_ACTIVE_HIGH         true
#define STARTUP_BEEP_MS            60

// =============================================================================
// 4. TIMING, TIMEOUTS & REFRESH INTERVALS
// =============================================================================
#define SERIAL_BAUD_RATE           115200
#define WIFI_CONNECT_TIMEOUT_MS    15000UL
#define HTTP_TIMEOUT_MS            5000UL
#define WIFI_RECONNECT_INTERVAL_MS 10000UL
#define STATUS_REFRESH_INTERVAL_MS 15000UL
#define CARD_NOTICE_DURATION_MS    2000UL

#endif // CONFIG_H
