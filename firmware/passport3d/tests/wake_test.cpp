#include "wake_fake.h"
#include "engines/lite_audio_engine.h"

int main(int argc, char** argv) {
    assert(argc == 2);
    scenario = argv[1];
    AudioCodec codec;
    LiteAudioEngine engine;
    int frames = 0, hits = 0;
    engine.OnOutput([&](std::vector<int16_t>&& pcm) {
        assert(pcm.size() == 960);
        ++frames;
    });
    engine.OnWakeWordDetected([&](const std::string& word) {
        assert(word == "fake");
        ++hits;
    });
    assert(engine.Initialize(&codec, 60, nullptr));
    assert(loads == 0 && !engine.HasWakeWord());
    for (int turn = 1; turn <= 3; ++turn) {
        const bool ready = scenario == "ok";
        assert(engine.RestoreWakeWordResources() == ready);
        assert(engine.HasWakeWord() == ready);
        engine.EnableWakeWordDetection(true);
        assert(engine.IsWakeWordDetectionEnabled() == ready);
        for (int i = 0; i < 6; ++i) engine.Feed(std::vector<int16_t>(160));
        assert(hits == (ready ? turn : 0) && hits == detections);
        assert(!engine.IsWakeWordDetectionEnabled() && frames == turn - 1);
        engine.EnableWakeWordDetection(false);
        engine.ReleaseWakeWordResources();
        assert(!engine.HasWakeWord() && creates == destroys);
        engine.EnableVoiceProcessing(true);
        for (int i = 0; i < 6; ++i) engine.Feed(std::vector<int16_t>(160));
        engine.EnableVoiceProcessing(false);
        assert(frames == turn && detections == hits);
    }
    assert(loads == ((scenario == "low" || scenario == "fragmented") ? 0 : 1));
    if (scenario == "ok" || scenario == "reserve") assert(destroys == 3);
}
