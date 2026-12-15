#pragma once
#include <cstring>
#include <new>
#include <esp_heap_caps.h>
#include <model_path.h>
#include "passport_model.h"

namespace passport {
constexpr auto kAudioCaps = MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT;

// Conservative development guards, not measured peak consumption. ESP-SR's
// srmodel_load allocates metadata without checking individual malloc results.
inline bool HasAudioReserve() {
    return heap_caps_get_free_size(kAudioCaps) >= 48 * 1024;
}

inline srmodel_list_t* WakeModels() {
    if (heap_caps_get_free_size(kAudioCaps) < 80 * 1024 ||
        heap_caps_get_largest_free_block(kAudioCaps) < 24 * 1024) {
        return nullptr;
    }
    // ESP-SR stores a global model list. Only the detector is released and
    // restored around conversations and notifications. The immutable pack lives in app flash.
    static srmodel_list_t* const models = srmodel_load(kPassportModel);
    if (!models || models->num != 1 || !models->model_name || !models->model_name[0] ||
        std::strcmp(models->model_name[0], "wn9s_nihaoxiaozhi") != 0) {
        return nullptr;
    }
    return models;
}
}  // namespace passport
