// Fake hardware only. The generated process takes SP1 frames on stdin with
// --stdio. No device, USB, persistent storage or network access.
#include <algorithm>
#include <cassert>
#include <cstdint>
#include <cstring>
#include <iostream>
#include <map>
#include <string>
#include <unistd.h>

#define CONFIG_IDF_TARGET_ESP32C3 1
#define CONFIG_ESP_CONSOLE_USB_SERIAL_JTAG 1
#define pdMS_TO_TICKS(x) (x)
constexpr int ESP_OK = 0, ESP_ERR_NVS_NOT_FOUND = -2, NVS_READONLY = 1, NVS_READWRITE = 2;
constexpr int ADC_UNIT_1 = 1, ADC_CHANNEL_0 = 0, ADC_ATTEN_DB_12 = 12, ADC_BITWIDTH_12 = 12;
using nvs_handle_t = int;
using adc_oneshot_unit_handle_t = int*;
struct adc_oneshot_unit_init_cfg_t { int unit_id; };
struct adc_oneshot_chan_cfg_t { int atten, bitwidth; };
struct usb_serial_jtag_driver_config_t { uint32_t tx_buffer_size, rx_buffer_size; };

struct Hardware {
    int64_t now = 0;
    int raw = 0, opens = 0, writes = 0, commits = 0, installs = 0;
    bool adc = false, entropy = false, stdio_mode = false, installed = false;
    std::string fail, input, output;
    std::map<std::string, std::string> storage;
} hw;

int nvs_open(const char* name, int mode, int* handle) {
    assert(!strcmp(name, "sprout_vps"));
    if (hw.fail == "open") return -1;
    *handle = mode;
    ++hw.opens;
    return 0;
}
void nvs_close(int) { assert(--hw.opens == 0); }
int nvs_set_blob(int h, const char* key, const void* value, size_t size) {
    assert(h == NVS_READWRITE && !strcmp(key, "route_v1"));
    ++hw.writes;
    if (hw.fail == "set") return -1;
    hw.storage[key] = std::string(static_cast<const char*>(value), size);  // Model NVS writing even if commit later fails.
    return 0;
}
int nvs_commit(int h) {
    assert(h == NVS_READWRITE);
    ++hw.commits;
    return hw.fail == "commit" ? -1 : 0;
}
int nvs_get_blob(int h, const char* key, void* buf, size_t* len) {
    assert(h == NVS_READONLY && !strcmp(key, "route_v1"));
    if (hw.fail == "get") return -1;
    if (!hw.storage.count(key)) return ESP_ERR_NVS_NOT_FOUND;
    std::string value = hw.storage.at(key);
    if (hw.fail == "mismatch") value[0] = 'z';
    if (value.size() > *len) return -1;
    *len = value.size();
    memcpy(buf, value.data(), *len);
    return 0;
}
int nvs_get_str(int h, const char* key, char* buf, size_t* len) {
    assert(h == NVS_READONLY && (!strcmp(key, "url") || !strcmp(key, "token")));
    if (!hw.storage.count(key)) return ESP_ERR_NVS_NOT_FOUND;
    const auto& value = hw.storage.at(key);
    if (value.size() >= *len) return -1;
    *len = value.size() + 1;
    memcpy(buf, value.c_str(), *len);
    return 0;
}

int64_t esp_timer_get_time() { return hw.now; }
void vTaskDelay(int ticks) { hw.now += ticks * 1000; }
int adc_oneshot_new_unit(adc_oneshot_unit_init_cfg_t* c, int** h) {
    assert(c->unit_id == ADC_UNIT_1);
    if (hw.fail == "adc") return -1;
    *h = &hw.raw;
    hw.adc = true;
    return 0;
}
int adc_oneshot_config_channel(int*, int ch, adc_oneshot_chan_cfg_t* c) {
    assert(ch == 0 && c->atten == 12 && c->bitwidth == 12);
    return hw.fail == "config" ? -1 : 0;
}
int adc_oneshot_read(int* h, int ch, int* value) {
    assert(hw.adc && ch == 0);
    *value = hw.fail == "released" && hw.now > 1500000 ? 4000 : *h;
    return hw.fail == "adc_read" ? -1 : 0;
}
int adc_oneshot_del_unit(int*) { hw.adc = false; return hw.fail == "del" ? -1 : 0; }
void bootloader_random_enable() { assert(!hw.adc); hw.entropy = true; }
void bootloader_random_disable() { hw.entropy = false; }
void esp_fill_random(void* dst, size_t len) {
    assert(hw.entropy && len == 8);
    memset(dst, 0xab, len);
}
bool usb_serial_jtag_is_driver_installed() { return hw.installed; }
bool usb_serial_jtag_is_connected() { return hw.fail != "disconnect"; }
int usb_serial_jtag_driver_install(usb_serial_jtag_driver_config_t* c) {
    assert(!hw.installed && c->rx_buffer_size >= 362);
    ++hw.installs;
    return hw.fail == "driver" ? -1 : 0;
}
int usb_serial_jtag_write_bytes(const void* src, size_t n, uint32_t ticks) {
    assert(ticks <= 250);
    if (hw.fail == "tx") return 0;
    hw.output.append(static_cast<const char*>(src), n);
    if (hw.stdio_mode) std::cout.write(static_cast<const char*>(src), n).flush();
    return static_cast<int>(n);
}
int usb_serial_jtag_read_bytes(void* dst, uint32_t n, uint32_t ticks) {
    if (hw.stdio_mode) {
        auto count = read(STDIN_FILENO, dst, n);
        return count > 0 ? static_cast<int>(count) : -1;
    }
    assert(!hw.adc && hw.now >= 2000000 && hw.now < 32100000);
    if (hw.fail == "rx") return -1;
    if (hw.fail == "late" && !hw.output.empty()) hw.now += 30000000;
    if (hw.input.empty()) vTaskDelay(ticks);
    size_t take = std::min<size_t>(std::min<uint32_t>(n, 7), hw.input.size());
    memcpy(dst, hw.input.data(), take);
    hw.input.erase(0, take);
    return static_cast<int>(take);
}

#include "passport_pair.h"

int main(int argc, char** argv) {
    using namespace passport;
    if (argc == 2 && !strcmp(argv[1], "--stdio")) {
        hw.stdio_mode = true;
        return PairAtBoot() && hw.commits == 1 ? 0 : 1;
    }
    const std::string url = "wss://voice.example.invalid/xiaozhi/v1/";
    const std::string token = std::string(56, 'b') + "01234567";
    const std::string hello = "SP1 HELLO\n", nonce = "abababababababab";
    const std::string ready = "SP1 READY " + nonce + "\n", ok = "SP1 OK " + nonce + "\n";
    const std::string prefix = "SP1 SET " + nonce + " ";
    const std::string record = url + " " + token, frame = prefix + record + "\n";
    const std::string old = "wss://old.invalid/xiaozhi/v1/ " + token;
    const auto run = [&](const std::string& input, const std::string& fault = "",
                         int raw = 0, bool installed = false) {
        hw = Hardware{};
        hw.raw = raw;
        hw.fail = fault;
        hw.installed = installed;
        hw.storage = {{"route_v1", old}, {"wifi", "untouched"}};
        hw.input = input;
        bool paired = PairAtBoot();
        assert(!hw.adc && !hw.entropy && !hw.opens && hw.storage.at("wifi") == "untouched");
        assert(hw.output.find(token) == std::string::npos && hw.output.find(url) == std::string::npos);
        return paired;
    };
    for (auto fault : {"adc", "config", "adc_read", "released", "del"}) {
        assert(!run(hello + frame, fault) && !hw.installs && !hw.writes && hw.output.empty());
    }
    for (int raw : {-1, 181, 490, 1000, 4095}) {
        assert(!run(hello + frame, "", raw) && !hw.installs && !hw.writes);
    }
    for (bool installed : {false, true}) {
        assert(run(hello + hello + frame + frame, "", 0, installed));
        assert(hw.installs == !installed && hw.output == ready + ready + ok);
        assert(hw.commits == 1 && hw.writes == 1 && hw.storage.at("route_v1") == record);
        std::string host, key;
        assert(ReadVpsRoute(host, key) && host == url && key == token && !hw.opens);
    }
    const auto reject = [&](const std::string& input) {
        assert(run(input) && !hw.writes && hw.storage.at("route_v1") == old);
        assert(hw.output == "SP1 ERR\n" || hw.output == ready + "SP1 ERR\n");
    };
    reject(frame);
    reject(hello + frame.substr(0, frame.size() - 1));
    assert(hw.now >= 32000000 && hw.now < 32100000);
    reject(hello + std::string(362, 'x') + "\n" + frame);
    reject(hello + prefix + record + '\0' + "\n");
    reject(hello + prefix + record + "\r\n");
    reject(hello + "SP1 SET 0000000000000000 " + record + "\n" + frame);
    reject(hello + prefix + "wss://127.0.0.1/xiaozhi/v1/ " + token + "\n");
    reject(hello + prefix + url + " " + std::string(64, 'a') + "\n");
    for (auto fault : {"driver", "tx", "rx", "late", "disconnect", "open"}) {
        assert(run(hello + frame, fault) && !hw.writes && hw.output.find(" OK ") == std::string::npos);
    }
    for (auto fault : {"set", "commit", "get", "mismatch"}) {
        assert(run(hello + frame, fault) && hw.output == ready + "SP1 ERR\n");
    }
    hw = Hardware{};
    std::string host, key;
    hw.storage = {{"url", url}, {"token", token}};
    assert(ReadVpsRoute(host, key) && host == url && key == token);
    for (auto broken : {std::string(), record + '\0' + "extra", std::string(520, 'x'), url + " bad"}) {
        hw.storage["route_v1"] = broken;
        assert(!ReadVpsRoute(host, key) && !hw.opens);
    }
    hw.fail = "get";
    assert(!ReadVpsRoute(host, key) && !hw.opens);
    const std::string label(63, 'a');
    auto longest = "wss://" + label + "." + label + "." + label + "." + label.substr(2) + "/xiaozhi/v1/";
    assert(run(hello + prefix + longest + " " + token + "\n") && hw.output == ready + ok);
    assert(ReadVpsRoute(host, key) && host == longest && key == token);
}
