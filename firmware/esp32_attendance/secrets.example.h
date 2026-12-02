/**
 * @file secrets.example.h
 * @brief Template for local Wi-Fi and Device API Key credentials.
 *
 * INSTRUCTIONS:
 * 1. Copy this file to 'secrets.h' in the same folder (if not already created).
 * 2. Replace WIFI_SSID and WIFI_PASSWORD with your 2.4 GHz Wi-Fi credentials.
 * 3. Ensure DEVICE_API_KEY matches DEVICE_API_KEYS["ESP32_ATTENDANCE_01"] in .env.
 * 4. NEVER commit 'secrets.h' to Git or share its contents.
 */

#ifndef SECRETS_H
#define SECRETS_H

#define WIFI_SSID       "YOUR_WIFI_SSID"
#define WIFI_PASSWORD   "YOUR_WIFI_PASSWORD"
#define DEVICE_API_KEY  "REPLACE_WITH_DEVICE_API_KEY_FROM_ENV"

#endif // SECRETS_H
