// Board-local LVGL view. See LICENSE for the upstream display and board license.
#pragma once

#include "application.h"
#include "display/lcd_display.h"
#include "sprout3d.h"

#include <atomic>
#include <cstring>
#include <cstdlib>
#ifdef PASSPORT_FLASH_FRAMES
#include <array>
#include "sprout_flash_frames.h"
#else
#include <esp_heap_caps.h>
#endif

namespace passport {

#ifdef PASSPORT_FLASH_FRAMES
// Give every unique frame an immutable identity, including for the LVGL cache.
// constexpr prevents a runtime copy into a writable framebuffer.
static constexpr lv_image_dsc_t FlashImage(const uint8_t* data) {
    lv_image_dsc_t image{};
    image.header.magic = LV_IMAGE_HEADER_MAGIC;
    image.header.cf = LV_COLOR_FORMAT_RGB565;
    image.header.w = 96;
    image.header.h = 96;
    image.header.stride = 96 * sizeof(uint16_t);
    image.data_size = 96 * 96 * sizeof(uint16_t);
    image.data = data;
    return image;
}

static inline const lv_image_dsc_t* FlashFrame(sprout3d::Mode mode, uint32_t ms) {
    using namespace sprout3d;
    static constexpr auto images = [] {
        std::array<lv_image_dsc_t, sizeof(kFrames) / sizeof(kFrames[0])> result{};
        for (unsigned i = 0; i < result.size(); ++i) result[i] = FlashImage(kFrames[i]);
        return result;
    }();
    const auto index = kFrameIndex[static_cast<unsigned>(mode)][(ms / 125) % 16];
    return &images[index];
}
#endif

class SproutDisplay final : public SpiLcdDisplay {
public:
    using SpiLcdDisplay::SpiLcdDisplay;

    void SetupUI() override {
        SpiLcdDisplay::SetupUI();
        DisplayLockGuard lock(this);
        if (!lock || !emoji_box_ || !emoji_label_ || !emoji_image_ || timer_) return;

        // A child of the original emoji container stays behind the caption bar and
        // disappears with its parent during activation and image previews.
        avatar_ = lv_image_create(emoji_box_);
        if (!avatar_) return;
        lv_obj_add_flag(avatar_, LV_OBJ_FLAG_HIDDEN);
        lv_obj_center(avatar_);
        lv_obj_add_event_cb(avatar_, OnDelete, LV_EVENT_DELETE, this);
        timer_ = lv_timer_create(OnTick, 125, this);
        if (!timer_) lv_obj_delete(avatar_);
    }

    ~SproutDisplay() override {
        // The ESP LVGL port uses an infinite wait for timeout zero. Never let
        // a timer keep the address of a display that is being destroyed.
        if (!Lock(0)) std::abort();
        if (avatar_) lv_obj_delete(avatar_);
        Unlock();
    }

    void SetChatMessage(const char* role, const char* content) override {
        if (role && !std::strcmp(role, "assistant")) {
            if (content && *content) waiting_.store(false);
        } else {
            waiting_.store(role && !std::strcmp(role, "user") && content && *content);
        }
        SpiLcdDisplay::SetChatMessage(role, content);
    }

    void SetStatus(const char* status) override {
        // tts/start switches to Speaking before the first caption arrives.
        // A stop or abort resets on entry to Listening or Idle, even between ticks.
        if (Application::GetInstance().GetDeviceState() != kDeviceStateSpeaking) {
            waiting_.store(false);
        }
        SpiLcdDisplay::SetStatus(status);
    }

    void SetEmotion(const char* emotion) override {
        // Leave warnings, sleep, pairing and update icons to the upstream UI.
        const char* icons[] = {"warning", "cancel", "cloud_off", "link", "download",
                               "cloud_download", "sleepy", "robot_2"};
        if (!emotion) return;
        bool system = false;
        for (const char* icon : icons) {
            if (!std::strcmp(emotion, icon)) system = true;
        }
        // The port uses a recursive mutex. Retain it until the base UI has
        // applied its visibility changes so the timer cannot race them.
        DisplayLockGuard lock(this);
        if (!lock) return;
        system_ = system;
        Restore();
        SpiLcdDisplay::SetEmotion(emotion);
    }

private:
    lv_obj_t* avatar_ = nullptr;
    lv_timer_t* timer_ = nullptr;
#ifdef PASSPORT_FLASH_FRAMES
    const lv_image_dsc_t* image_ = nullptr;
#else
    lv_image_dsc_t image_{};
    uint16_t* pixels_ = nullptr;
#endif
    std::atomic<bool> waiting_{false};
    bool system_ = false;
    bool visible_ = false;
    bool image_was_visible_ = false;
    bool label_was_visible_ = false;

    static void OnDelete(lv_event_t* event) {
        auto* self = static_cast<SproutDisplay*>(lv_event_get_user_data(event));
        if (self->timer_) lv_timer_delete(self->timer_);
        self->timer_ = nullptr;
        self->avatar_ = nullptr;
#ifdef PASSPORT_FLASH_FRAMES
        self->image_ = nullptr;
#else
        heap_caps_free(self->pixels_);
        self->pixels_ = nullptr;
#endif
        self->visible_ = false;
    }

    void Restore() {
        if (!visible_) return;
        lv_obj_add_flag(avatar_, LV_OBJ_FLAG_HIDDEN);
        if (image_was_visible_) lv_obj_remove_flag(emoji_image_, LV_OBJ_FLAG_HIDDEN);
        if (label_was_visible_) lv_obj_remove_flag(emoji_label_, LV_OBJ_FLAG_HIDDEN);
        visible_ = false;
    }

#ifndef PASSPORT_FLASH_FRAMES
    // Defer the single framebuffer allocation until general startup is done.
    // Leave a reserve for networking, audio and LVGL. This is a heuristic,
    // not a measurement of peak heap consumption on a device.
    bool Allocate() {
        constexpr uint32_t bytes = 96 * 96 * sizeof(uint16_t);
        constexpr uint32_t caps = MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT;
        if (heap_caps_get_free_size(caps) < bytes + 48 * 1024) return false;
        pixels_ = static_cast<uint16_t*>(heap_caps_malloc(bytes, caps));
        if (!pixels_) return false;
        image_.header.magic = LV_IMAGE_HEADER_MAGIC;
        image_.header.cf = LV_COLOR_FORMAT_RGB565;
        image_.header.w = 96;
        image_.header.h = 96;
        image_.header.stride = 96 * sizeof(uint16_t);
        image_.data_size = bytes;
        image_.data = reinterpret_cast<const uint8_t*>(pixels_);
        return true;
    }
#endif

    static void OnTick(lv_timer_t* timer) {
        // Called by LVGL, already serialized by the port. No network, audio
        // operations or blocking lock in this callback.
        auto* self = static_cast<SproutDisplay*>(lv_timer_get_user_data(timer));
        self->Update(Application::GetInstance().GetDeviceState(), lv_tick_get());
    }

    void Update(DeviceState state, uint32_t ms) {
        using sprout3d::Mode;
        if (system_ || lv_obj_has_flag(emoji_box_, LV_OBJ_FLAG_HIDDEN)) {
            Restore();
            return;
        }
        Mode mode;
        switch (state) {
            case kDeviceStateIdle:
                mode = Mode::Idle;
                break;
            case kDeviceStateListening:
                mode = waiting_.load() ? Mode::Thinking : Mode::Listening;
                break;
            case kDeviceStateSpeaking:
                mode = waiting_.load() ? Mode::Thinking : Mode::Speaking;
                break;
            default:
                Restore();
                return;
        }
#ifdef PASSPORT_FLASH_FRAMES
        const auto* next = FlashFrame(mode, ms);
        if (!visible_ || next != image_) {
            image_ = next;
            lv_image_set_src(avatar_, image_);
        }
#else
        if (!pixels_ && !Allocate()) {
            lv_timer_pause(timer_);
            return;
        }
        sprout3d::render(pixels_, mode, ms);
#endif
        if (!visible_) {
            label_was_visible_ = !lv_obj_has_flag(emoji_label_, LV_OBJ_FLAG_HIDDEN);
            image_was_visible_ = !lv_obj_has_flag(emoji_image_, LV_OBJ_FLAG_HIDDEN);
            lv_obj_add_flag(emoji_label_, LV_OBJ_FLAG_HIDDEN);
            lv_obj_add_flag(emoji_image_, LV_OBJ_FLAG_HIDDEN);
#ifndef PASSPORT_FLASH_FRAMES
            lv_image_set_src(avatar_, &image_);
#endif
            lv_obj_remove_flag(avatar_, LV_OBJ_FLAG_HIDDEN);
            visible_ = true;
        }
        lv_obj_invalidate(avatar_);
    }
};

}  // namespace passport
