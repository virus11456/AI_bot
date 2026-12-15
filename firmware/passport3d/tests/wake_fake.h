#pragma once
#include <cassert>
#include <cstddef>
#include <cstdint>
#include <cstring>
#include <string>

#define ESP_LOGI(...) ((void)0)
#define ESP_LOGW(...) ((void)0)
#define ESP_LOGE(...) ((void)0)
#define ESP_WN_PREFIX "wn"
#define MALLOC_CAP_INTERNAL 1
#define MALLOC_CAP_8BIT 2
#define DET_MODE_95 95
class AudioCodec {
public:
    int input_channels() const { return 1; }
};

inline std::string scenario;
inline int loads = 0, creates = 0, destroys = 0, detections = 0;
inline size_t heap_caps_get_free_size(int caps) {
    assert(caps == 3);
    if (scenario == "low") return 80 * 1024 - 1;
    if (scenario == "reserve" && creates > destroys) return 48 * 1024 - 1;
    return 80 * 1024;
}
inline size_t heap_caps_get_largest_free_block(int caps) {
    assert(caps == 3);
    return 24 * 1024 - (scenario == "fragmented");
}
struct srmodel_list_t { int num; char** model_name; };
inline srmodel_list_t* srmodel_load(const void* pack) {
    assert(static_cast<const unsigned char*>(pack)[0] == 1);
    ++loads;
    static char name[] = "wn9s_nihaoxiaozhi";
    static char* names[] = {name};
    static srmodel_list_t models{1, names};
    if (scenario == "missing") return nullptr;
    if (scenario == "wrong") name[4] = 'x';
    if (scenario == "extra") models.num = 2;
    return &models;
}
inline void esp_srmodel_deinit(srmodel_list_t*) { assert(false); }
inline char* esp_srmodel_filter(srmodel_list_t* m, const char*, const char*) {
    return m->model_name[0];
}

struct model_iface_data_t {};
struct esp_wn_iface_t {
    model_iface_data_t* create(const char* model, int mode) {
        assert(std::strcmp(model, "wn9s_nihaoxiaozhi") == 0 && mode == DET_MODE_95);
        if (scenario == "no-ram") return nullptr;
        ++creates;
        return new model_iface_data_t();
    }
    void destroy(model_iface_data_t* d) { ++destroys; delete d; }
    int get_samp_rate(model_iface_data_t*) { return scenario == "rate" ? 8000 : 16000; }
    int get_samp_chunksize(model_iface_data_t*) {
        if (scenario == "oversize") return 1601;
        return scenario == "zero" ? 0 : 320;
    }
    int detect(model_iface_data_t*, int16_t*) { ++detections; return 1; }
    const char* get_word_name(model_iface_data_t*, int) { return "fake"; }
};
inline esp_wn_iface_t* esp_wn_handle_from_name(char*) {
    static esp_wn_iface_t api;
    return scenario == "no-interface" ? nullptr : &api;
}
