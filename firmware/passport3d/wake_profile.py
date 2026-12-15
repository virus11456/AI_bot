"""Optional local wake profile, applied after the factory safety overlay."""
import hashlib
from pathlib import Path


CMAKE = """
if(NOT CMAKE_BUILD_EARLY_EXPANSION)
    if(NOT CONFIG_IDF_TARGET_ESP32C3 OR NOT CONFIG_FLASH_NONE_ASSETS OR NOT ESP_SR_COMPONENT_PATH)
        message(FATAL_ERROR "Passport wake requires C3, no external assets and ESP-SR")
    endif()
    idf_build_get_property(python PYTHON)
    execute_process(
        COMMAND "${python}" -B "${CMAKE_CURRENT_SOURCE_DIR}/wake_model.py"
                "${ESP_SR_COMPONENT_PATH}" "${CMAKE_CURRENT_BINARY_DIR}/passport_model.h"
        RESULT_VARIABLE wake_result)
    if(NOT "${wake_result}" STREQUAL "0")
        message(FATAL_ERROR "Cannot verify or pack the Passport wake model")
    endif()
    target_include_directories(${COMPONENT_LIB} PRIVATE "${CMAKE_CURRENT_BINARY_DIR}")
endif()
"""

# Stop capture and free the detector before either kind of channel open.
# A channel already open on OK can enter listening directly.
RELEASE = """    audio_service_.EnableWakeWordDetection(false);
    audio_service_.ReleaseWakeWordResources();
"""

# Inclusive line ranges guarded by full Git blob verification.
PATCHES = {
    # Digest and line numbers AFTER the required factory overlay.
    "main/application.cc": ("d0844740d596e5fc2de143125e321ae12dc66fb0", [
        (763, 762, RELEASE),
        (838, 837, """    if (state != kDeviceStateIdle) {
        return;  // Ignore late detections after leaving standby.
    }
"""),
        (899, 898, RELEASE),
        (963, 962, "".join("        " + line for line in RELEASE.splitlines(keepends=True))),
    ]),
    "main/idf_component.yml": ("2811b691d23075e1b8fe4c7d5fe20d63af680012", []),
    "main/audio/audio_service.cc": ("7f7582b5e0c75590fb324b87c72f6ce75395d8de", []),
    "main/CMakeLists.txt": ("d60f52e3cea98892a48bef5744c3e277266f0c19", [(405, 404, CMAKE)]),
    "main/audio/engines/lite_audio_engine.cc": ("346dde2921144245e565b6b824fac0f869a2c6cc", [
        (5, 4, '#include "passport_wake.h"\n'),
        # AudioService calls RestoreWakeWordResources before enabling detection.
        # Keep microphone initialization independent of this optional allocation.
        (19, 31, """    should_have_wake_word_ = true;
"""),
        (148, 148, """    models_list_ = passport::WakeModels();
    if (!models_list_) {
        ESP_LOGW(TAG, "WakeNet unavailable, use OK");
        return false;
    }
    std::unique_ptr<EspWakeWord> wake_word(new (std::nothrow) EspWakeWord());
    if (!wake_word) {
        return false;
    }
"""),
        (155, 155, """    if (!wake_word->Initialize(codec_, models_list_) || !passport::HasAudioReserve()) {
"""),
    ]),
    "main/audio/wake_words/esp_wake_word.cc": ("51f3d7d5f5d85a8b1e2bc41d8c70c0f3e6f06bce", [
        # Never attempt the default external "model" partition.
        (22, 27, "    wakenet_model_ = models_list;\n"),
        (56, 56, """    if (frequency != 16000 || audio_chunksize <= 0 || audio_chunksize > 1600) {
        return false;
    }
"""),
    ]),
}


def apply_wake(out):
    pending = {}
    for name, (digest, hunks) in PATCHES.items():
        path = out / name
        if path.is_symlink() or not path.is_file():
            raise ValueError(f"Expected regular file: {name}")
        data = path.read_bytes()
        if hashlib.sha1(f"blob {len(data)}\0".encode() + data).hexdigest() != digest:
            raise ValueError(f"Unexpected wake profile source: {name}")
        if hunks:
            lines = data.decode("utf-8").splitlines(keepends=True)
            for first, last, replacement in reversed(hunks):
                lines[first - 1:last] = [replacement]
            pending[path] = "".join(lines)
    for dest in ("main/wake_model.py", "main/audio/engines/passport_wake.h"):
        with (out / dest).open("xb") as target:
            target.write(Path(__file__).with_name(Path(dest).name).read_bytes())
    for path, code in pending.items():
        path.write_text(code, encoding="utf-8")
    from flash_frames import generate
    generate(out)
