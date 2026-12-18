#pragma once

#include "passport_vps.h"
#include <bootloader_random.h>
#include <driver/usb_serial_jtag.h>
#include <esp_adc/adc_oneshot.h>
#include <esp_random.h>
#include <esp_timer.h>
#include <freertos/FreeRTOS.h>
#include <freertos/task.h>

#if !CONFIG_IDF_TARGET_ESP32C3 || !CONFIG_ESP_CONSOLE_USB_SERIAL_JTAG
#error "Passport pairing requires the C3 native USB Serial/JTAG profile"
#endif

namespace passport {

// GPIO0 is the board's ADC1 ladder. UP shorts to ground. Use a conservative
// raw 12-bit threshold below DOWN (~300 mV) and release the ADC before the BSP.
inline bool PairButtonHeld() {
    adc_oneshot_unit_handle_t adc = nullptr;
    adc_oneshot_unit_init_cfg_t unit{};
    unit.unit_id = ADC_UNIT_1;
    if (adc_oneshot_new_unit(&unit, &adc) != ESP_OK) return false;
    adc_oneshot_chan_cfg_t cfg{};
    cfg.atten = ADC_ATTEN_DB_12;
    cfg.bitwidth = ADC_BITWIDTH_12;
    bool held = adc_oneshot_config_channel(adc, ADC_CHANNEL_0, &cfg) == ESP_OK;
    const int64_t until = esp_timer_get_time() + 2000000;
    while (held) {
        int raw = -1;
        held = adc_oneshot_read(adc, ADC_CHANNEL_0, &raw) == ESP_OK &&
               raw >= 0 && raw <= 180;
        if (!held || esp_timer_get_time() >= until) break;
        vTaskDelay(pdMS_TO_TICKS(25) + 1);
    }
    return adc_oneshot_del_unit(adc) == ESP_OK && held;
}

inline bool SaveVpsRoute(const std::string& record) {
    std::string url, token;
    if (!SplitVpsRoute(record, url, token)) return false;
    nvs_handle_t handle;
    if (nvs_open("sprout_vps", NVS_READWRITE, &handle) != ESP_OK) return false;
    // IDF's nvs_set_str debug output includes the value. Use a length-delimited blob.
    const bool saved = nvs_set_blob(handle, "route_v1", record.data(), record.size()) == ESP_OK &&
                       nvs_commit(handle) == ESP_OK;
    nvs_close(handle);
    if (!saved || nvs_open("sprout_vps", NVS_READONLY, &handle) != ESP_OK) return false;
    std::string check(record.size(), '\0');
    size_t len = check.size();
    const auto rc = nvs_get_blob(handle, "route_v1", check.data(), &len);
    nvs_close(handle);
    return rc == ESP_OK && len == check.size() && record == check;
}

inline bool PairReply(const std::string& line) {
    return usb_serial_jtag_write_bytes(line.data(), line.size(), pdMS_TO_TICKS(250)) ==
           static_cast<int>(line.size());
}

inline std::string PairNonce() {
    // The ADC has been released and neither Wi-Fi nor BT has started.
    uint8_t bytes[8];
    bootloader_random_enable();
    esp_fill_random(bytes, sizeof(bytes));
    bootloader_random_disable();
    std::string nonce;
    constexpr char hex[] = "0123456789abcdef";
    for (auto b : bytes) {
        nonce += hex[b >> 4];
        nonce += hex[b & 15];
    }
    return nonce;
}

// No console readline, echo, network, or device identifiers. Return immediately
// after a single attempt. Returning from app_main leaves the board offline.
inline bool PairAtBoot() {
    if (!PairButtonHeld()) return false;
    if (!usb_serial_jtag_is_driver_installed()) {
        usb_serial_jtag_driver_config_t config{};
        config.rx_buffer_size = 1024;
        config.tx_buffer_size = 256;
        if (usb_serial_jtag_driver_install(&config) != ESP_OK) return true;
    }
    const int64_t deadline = esp_timer_get_time() + 30000000;
    const auto nonce = PairNonce();
    const auto prefix = "SP1 SET " + nonce + " ";
    std::string line;
    bool ready = false;
    while (esp_timer_get_time() < deadline) {
        char data[64];
        const int count = usb_serial_jtag_read_bytes(data, sizeof(data), pdMS_TO_TICKS(50) + 1);
        if (count < 0 || esp_timer_get_time() >= deadline ||
            (ready && !usb_serial_jtag_is_connected())) break;
        for (int i = 0; i < count; ++i) {
            const char ch = data[i];
            if (ch != '\n') {
                if (ch < ' ' || ch > '~' || line.size() >= 361) {
                    PairReply("SP1 ERR\n");
                    return true;  // Reject the entire session, including any suffix.
                }
                line += ch;
            } else if (line == "SP1 HELLO") {
                if (!PairReply("SP1 READY " + nonce + "\n")) return true;
                ready = true;
                line.clear();
            } else {
                if (ready && line.compare(0, prefix.size(), prefix) == 0 &&
                    esp_timer_get_time() < deadline && usb_serial_jtag_is_connected() &&
                    SaveVpsRoute(line.substr(prefix.size()))) {
                    PairReply("SP1 OK " + nonce + "\n");
                } else {
                    PairReply("SP1 ERR\n");
                }
                return true;
            }
        }
    }
    PairReply("SP1 ERR\n");
    return true;
}

}  // namespace passport
