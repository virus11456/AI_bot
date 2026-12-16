#pragma once

#include <cstring>
#include <string>
#include <nvs.h>

namespace passport {

// This lab transport accepts one canonical form only. Use a DNS name with a
// trusted certificate on the default TLS port. Reject userinfo, ports, IP
// literals, query strings, fragments, percent escapes and alternate paths.
inline bool ValidVpsUrl(const std::string& url) {
    constexpr char prefix[] = "wss://";
    constexpr char path[] = "/xiaozhi/v1/";
    const size_t start = sizeof(prefix) - 1;
    const size_t end = url.find('/', start);
    if (url.compare(0, start, prefix) || end == std::string::npos ||
        end - start > 253 || url.compare(end, std::string::npos, path)) return false;
    size_t label = start;
    for (size_t i = start; i <= end; ++i) {
        const char ch = url[i];
        if (ch == '.' || i == end) {
            if (i == label || i - label > 63 || url[label] == '-' || url[i - 1] == '-') return false;
            if (i == end) return label != start && url[label] >= 'a' && url[label] <= 'z';
            label = i + 1;
        } else if (!(ch >= 'a' && ch <= 'z') && !(ch >= '0' && ch <= '9') && ch != '-') {
            return false;
        }
    }
    return false;
}

// Match the open78 device bearer check. The TTS and model credentials never
// belong on the device.
inline bool ValidVpsToken(const std::string& token) {
    if (token.size() != 64) return false;
    unsigned mask = 0, distinct = 0;
    for (char c : token) {
        unsigned value;
        if (c >= '0' && c <= '9') value = c - '0';
        else if (c >= 'a' && c <= 'f') value = c - 'a' + 10;
        else return false;
        const unsigned bit = 1u << value;
        if (!(mask & bit)) ++distinct;
        mask |= bit;
    }
    return distinct >= 8;
}

inline bool ReadVpsRoute(std::string& url, std::string& token) {
    nvs_handle_t handle;
    if (nvs_open("sprout_vps", NVS_READONLY, &handle) != ESP_OK) return false;
    char host[272] = {}, secret[65] = {};
    size_t n = sizeof(host), m = sizeof(secret);
    const bool ok = nvs_get_str(handle, "url", host, &n) == ESP_OK &&
                    nvs_get_str(handle, "token", secret, &m) == ESP_OK;
    nvs_close(handle);
    if (!ok || !n || n > sizeof(host) || m != sizeof(secret) ||
        host[n - 1] || secret[m - 1] || std::strlen(host) != n - 1 ||
        std::strlen(secret) != m - 1 || !ValidVpsUrl(host) || !ValidVpsToken(secret)) return false;
    url = host;
    token = secret;
    return true;
}

}  // namespace passport
