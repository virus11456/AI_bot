"""Apply the 15-partition build profile only to prepare.py's fresh export."""
import hashlib
from pathlib import Path


TABLE = Path(__file__).with_name("passport15.csv")
TABLE_SHA256 = "60299727bac81e01717e59899c224fdccc43d55b7196c2bb208b23ae594e9c1b"
CONFIG = "main/boards/folotoy/ai-passport/config.json"

# Each hunk is an inclusive range of original lines at prepare.PIN. Verify every
# complete Git blob first so no hunk can silently shift onto unrelated code.
PATCHES = {
    CONFIG: ("967e209daf8922a44a7b90a0f9c1a6f0422c778c", [
        (10, 10, r'''                "CONFIG_PARTITION_TABLE_CUSTOM_FILENAME=\"partitions/passport15.csv\"",
                "CONFIG_FLASH_DEFAULT_ASSETS=n",
                "CONFIG_FLASH_NONE_ASSETS=y",
'''),
    ]),
    "main/main.cc": ("f7e8bc3bdc7f92f88bb88e412174bb08bd074f0c", [
        # Fail before starting the app if NVS cannot be initialized. Never erase it.
        (17, 23, "    ESP_ERROR_CHECK(nvs_flash_init());\n"),
    ]),
    "main/application.cc": ("e3b236209cec11453902486d2a30e40d45567f7f", [
        (371, 374, "    // Keep server activation and connection settings.\n"),
        (384, 443, "void Application::CheckAssetsVersion() {}\n\n"),
        (495, 503, ""),  # No automatic installation or OTA state changes.
        (1213, 1270, """bool Application::UpgradeFirmware(const std::string&, const std::string&) {
    return false;
}
"""),
    ]),
    "main/ota.cc": ("d812f0979da79eb0dd14111de7a737e5b9ca91d5", [
        (115, 118, "    // Use activation and transport configuration only.\n"),
        (217, 245, ""),  # Ignore firmware offers, including forced upgrades.
        (250, 396, """void Ota::MarkCurrentVersionValid() {}

bool Ota::Upgrade(const std::string&, std::function<void(int, size_t)>) {
    return false;
}
"""),
    ]),
    "main/mcp_server.cc": ("d58907120fa5019d003cbe709b247b0b38e844b4", [
        (140, 161, ""),  # self.upgrade_firmware
        (290, 299, ""),  # self.assets.set_download_url
    ]),
    "main/assets.cc": ("ee491196fd2791543b38c9ace4c7ada85996944a", [
        # Preserve the built-in font capability used by protocol.cc. No external
        # asset strategy is created, mapped or downloaded for this profile.
        (20, 67, """Assets::Assets() { UseBuiltInTextFontCapability(); }
Assets::~Assets() = default;

"""),
        (84, 681, """bool Assets::GetAssetData(const std::string&, void*&, size_t&) { return false; }
bool Assets::Apply(bool) { return false; }
bool Assets::Download(std::string, std::function<void(int, size_t)>) { return false; }
"""),
    ]),
}


def apply_profile(out):
    table = TABLE.read_bytes()
    if hashlib.sha256(table).hexdigest() != TABLE_SHA256:
        raise ValueError("Unexpected passport15.csv")
    pending = {}
    for name, (digest, hunks) in PATCHES.items():
        path = out / name
        if path.is_symlink() or not path.is_file():
            raise ValueError(f"Expected regular file: {name}")
        raw = path.read_bytes()
        if hashlib.sha1(f"blob {len(raw)}\0".encode() + raw).hexdigest() != digest:
            raise ValueError(f"Unexpected factory profile source: {name}")
        lines = raw.decode("utf-8").splitlines(keepends=True)
        for first, last, replacement in reversed(hunks):
            lines[first - 1:last] = [replacement]
        pending[path] = "".join(lines)

    with (out / "partitions" / TABLE.name).open("xb") as dest:
        dest.write(table)
    for path, code in pending.items():
        path.write_text(code, encoding="utf-8")
