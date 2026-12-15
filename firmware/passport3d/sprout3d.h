#pragma once
#include <stdint.h>

// prepare.py stages the project's original bitmap data beside this header.
// Host builds can also use the in-tree assets without a staging step.
#if defined(ESP_PLATFORM)
#include "sprites.h"
#else
#include "../../device/Sprout/sprites.h"
#endif

namespace sprout3d {

enum class Mode { Idle, Listening, Thinking, Speaking };

static_assert(sizeof(sprites) == 23 * 16 * 32 * sizeof(uint32_t),
              "Expected 23 sequences of 16 original 32x32 frames");

// Speaking uses the original mouth sequence, independent of amplitude.
// out must hold 96 * 96 host-order RGB565 pixels.
static inline void render(uint16_t *out, Mode mode, uint32_t ms) {
    unsigned expression = 0;
    switch (mode) {
        case Mode::Idle:      expression = 0; break;
        case Mode::Listening: expression = 21; break;
        case Mode::Thinking:  expression = 11; break;
        case Mode::Speaking:  expression = 22; break;
    }
    const uint32_t *rows = sprites[expression * 16 + (ms / 125) % 16];
    for (unsigned y = 0; y < 32; ++y) {
        uint32_t bits = rows[y];
        for (unsigned x = 0; x < 32; ++x, bits >>= 1) {
            const uint16_t color = (bits & 1) ? 0xfd05 : 0x0841;
            uint16_t *block = out + y * 3 * 96 + x * 3;
            for (unsigned dy = 0; dy < 3; ++dy) {
                uint16_t *line = block + dy * 96;
                line[0] = line[1] = line[2] = color;
            }
        }
    }
}

} // namespace sprout3d
