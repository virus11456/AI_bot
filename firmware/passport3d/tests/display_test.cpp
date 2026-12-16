// Host-only display doubles. No ESP-IDF dependencies or audio devices.
#include <initializer_list>
#include <cassert>
#include <cstdint>
#include <cstdlib>
#include <cstring>
#include "sprout3d.h"

enum DeviceState { kDeviceStateStarting, kDeviceStateIdle, kDeviceStateListening,
                   kDeviceStateSpeaking, kDeviceStateActivating };
struct Application {
    DeviceState state = kDeviceStateStarting;
    static Application& GetInstance() {
        static Application a;
        return a;
    }
    DeviceState GetDeviceState() { return state; }
};

struct lv_event_t { void* user; };
struct lv_obj_t {
    bool hidden = false;
    void (*deleter)(lv_event_t*) = nullptr;
    void* user = nullptr;
};
struct lv_image_dsc_t {
    struct { int magic, cf, w, h, stride; } header;
    uint32_t data_size;
    const uint8_t* data;
};
struct lv_timer_t {
    void (*callback)(lv_timer_t*);
    void* user;
    bool paused;
};
constexpr int LV_OBJ_FLAG_HIDDEN = 1, LV_EVENT_DELETE = 2, LV_IMAGE_HEADER_MAGIC = 3;
constexpr int LV_COLOR_FORMAT_RGB565 = 4, MALLOC_CAP_INTERNAL = 1, MALLOC_CAP_8BIT = 2;
static lv_obj_t avatar;
static lv_timer_t* timer;
static uint32_t now, available, allocations, frames;
static uint32_t attempts;
static bool fail_heap, fail_timer;
static const lv_image_dsc_t* source;
static int locks;
static bool in_tick;
lv_obj_t* lv_image_create(lv_obj_t*) { assert(locks); return &avatar; }
void lv_obj_add_flag(lv_obj_t* o, int) { assert(locks || in_tick); o->hidden = true; }
void lv_obj_remove_flag(lv_obj_t* o, int) { assert(locks || in_tick); o->hidden = false; }
bool lv_obj_has_flag(lv_obj_t* o, int) { return o->hidden; }
void lv_obj_center(lv_obj_t*) {}
void lv_obj_add_event_cb(lv_obj_t* o, void (*f)(lv_event_t*), int type, void* data) {
    assert(type == LV_EVENT_DELETE);
    o->deleter = f;
    o->user = data;
}
lv_timer_t* lv_timer_create(void (*f)(lv_timer_t*), int period, void* data) {
    assert(!timer && period == 125);
    if (fail_timer) return nullptr;
    return timer = new lv_timer_t{f, data, false};
}
void lv_obj_delete(lv_obj_t* o) {
    assert(locks);
    lv_event_t e{o->user};
    assert(o->deleter);
    o->deleter(&e);
    o->deleter = nullptr;
    o->user = nullptr;
    source = nullptr;
}
void lv_timer_delete(lv_timer_t* t) { assert(timer == t); delete t; timer = nullptr; }
void lv_timer_pause(lv_timer_t* t) { t->paused = true; }
void* lv_event_get_user_data(lv_event_t* e) { return e->user; }
void* lv_timer_get_user_data(lv_timer_t* t) { return t->user; }
void lv_obj_invalidate(lv_obj_t*) { ++frames; }
void lv_image_set_src(lv_obj_t*, const lv_image_dsc_t* d) { source = d; }
uint32_t lv_tick_get() { return now; }
uint32_t heap_caps_get_free_size(int) { return available; }
void* heap_caps_malloc(size_t n, int caps) {
    assert(n == 18432 && caps == (MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT));
    ++attempts;
    if (fail_heap) return nullptr;
    ++allocations;
    return std::malloc(n);
}
void heap_caps_free(void* p) { if (p) --allocations; std::free(p); }

struct SpiLcdDisplay {
    lv_obj_t box, image, label;
    lv_obj_t* emoji_box_ = &box;
    lv_obj_t* emoji_image_ = &image;
    lv_obj_t* emoji_label_ = &label;
    virtual ~SpiLcdDisplay() {}
    virtual void SetupUI() {}
    virtual void SetStatus(const char*) {}
    virtual void SetChatMessage(const char*, const char*) { ++messages; }
    virtual void SetEmotion(const char*) { image.hidden = true; label.hidden = false; }
    int messages = 0;
    bool Lock(int) { ++locks; return true; }
    void Unlock() { --locks; }
};
struct DisplayLockGuard {
    SpiLcdDisplay* display;
    explicit DisplayLockGuard(SpiLcdDisplay* d) : display(d) { d->Lock(0); }
    ~DisplayLockGuard() { display->Unlock(); }
    explicit operator bool() const { return true; }
};
#include "sprout_display.h"

void tick(DeviceState state) {
    Application::GetInstance().state = state;
    assert(timer && !timer->paused && !locks);
    in_tick = true;
    now += 125;
    timer->callback(timer);
    in_tick = false;
}
void expect(sprout3d::Mode mode) {
    uint16_t reference[96 * 96];
    sprout3d::render(reference, mode, now);
    assert(source && source->data_size == sizeof(reference));
    assert(!avatar.hidden && !std::memcmp(reference, source->data, sizeof(reference)));
}
int main() {
    using sprout3d::Mode;
    {
        passport::SproutDisplay d;
        available = 1024;
        d.SetupUI();
        tick(kDeviceStateIdle);
        assert(!frames && timer->paused && !allocations && !d.label.hidden);
    }
    assert(!timer && !locks);
    {
        passport::SproutDisplay d;
        available = 100 * 1024;
        d.SetupUI();
        d.SetupUI();
        tick(kDeviceStateStarting);
        assert(!frames && !allocations);
        tick(kDeviceStateIdle);
        expect(Mode::Idle);
        tick(kDeviceStateListening);
        expect(Mode::Listening);
        d.SetChatMessage("user", "test");
        tick(kDeviceStateListening);
        expect(Mode::Thinking);
        d.SetChatMessage("assistant", "reply");
        tick(kDeviceStateSpeaking);
        expect(Mode::Speaking);
        assert(d.messages == 2 && allocations == 1);
        d.SetStatus("listening");
        tick(kDeviceStateListening);
        expect(Mode::Listening);
        // open78 sends tts/start before GPT has produced any words.
        d.SetChatMessage("user", "你好");
        tick(kDeviceStateSpeaking);
        expect(Mode::Thinking);
        d.SetStatus("說話中");
        d.SetEmotion("happy");
        d.SetChatMessage("assistant", "");
        for (int i = 0; i < 16; ++i) {
            tick(kDeviceStateSpeaking);
            expect(Mode::Thinking);
        }
        d.SetChatMessage("assistant", "你好！");
        tick(kDeviceStateSpeaking);
        expect(Mode::Speaking);
        // Abort before the first caption. No tick is required between states.
        for (DeviceState stop : {kDeviceStateListening, kDeviceStateIdle}) {
            d.SetChatMessage("user", "another question");
            tick(kDeviceStateSpeaking);
            d.SetStatus("speaking");
            tick(kDeviceStateSpeaking);
            expect(Mode::Thinking);
            Application::GetInstance().state = stop;
            d.SetStatus(stop == kDeviceStateIdle ? "idle" : "listening");
            tick(stop);
            expect(stop == kDeviceStateIdle ? Mode::Idle : Mode::Listening);
            // A fresh reply without a transcript still uses the mouth animation.
            tick(kDeviceStateSpeaking);
            expect(Mode::Speaking);
        }
        assert(attempts == 1 && allocations == 1);
        tick(kDeviceStateActivating);
        assert(avatar.hidden && !d.label.hidden);
        d.SetEmotion("warning");
        tick(kDeviceStateIdle);
        assert(avatar.hidden && !d.label.hidden);
        d.SetEmotion("neutral");
        tick(kDeviceStateIdle);
        expect(Mode::Idle);
        d.box.hidden = true;
        tick(kDeviceStateIdle);
        assert(avatar.hidden && !d.label.hidden);
    }
    assert(!timer && !locks && !allocations);
    assert(!avatar.user && !avatar.deleter);
    attempts = frames = 0;
    {
        passport::SproutDisplay d;
        available = 67583;
        d.SetupUI();
        tick(kDeviceStateIdle);
        assert(!attempts && !frames && timer->paused && avatar.hidden && !d.label.hidden);
    }
    assert(!timer && !locks && !allocations && !avatar.user && !avatar.deleter);
    {
        passport::SproutDisplay d;
        available = 67584;
        d.SetupUI();
        tick(kDeviceStateIdle);
        assert(attempts == 1 && frames == 1 && allocations == 1 && !timer->paused);
        expect(Mode::Idle);
    }
    assert(!timer && !locks && !allocations && !avatar.user && !avatar.deleter);
    attempts = frames = 0;
    {
        passport::SproutDisplay d;
        fail_heap = true;
        d.SetupUI();
        tick(kDeviceStateListening);
        assert(attempts == 1 && !allocations && !frames && timer->paused);
        assert(avatar.hidden && !d.label.hidden && !source);
        fail_heap = false;
    }
    assert(!timer && !locks && !allocations && !avatar.user && !avatar.deleter);
    {
        passport::SproutDisplay d;
        fail_timer = true;
        d.SetupUI();
        assert(!timer && !avatar.user && !avatar.deleter && !d.label.hidden);
        assert(attempts == 1 && !frames && !source);
    }
    assert(!timer && !locks && !allocations && !avatar.user && !avatar.deleter);
}
