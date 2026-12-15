"""Pack one ESP-SR 2.4.7 model in the srmodel_load format. No model download."""
import hashlib
from pathlib import Path
import struct
import sys

# espressif/esp-sr 2f8c4b0459db5bbb39abd77adae27962d6d94bcb
MODEL = "wn9s_nihaoxiaozhi"
FILES = ("wn9_index", "wn9_data", "_MODEL_INFO_")
PACK_SHA256 = "44bb74871e382440873b22ce2c7d2aa5321873c30009bc18693ea079218ab93f"
LICENSE_SHA256 = "7d916fb00bc0742c47cafb0d0144b67f826d76779730b1cb8796045ea6ba1b9a"


def pack(component):
    manifest = (component / "idf_component.yml").read_text().splitlines()
    if [line for line in manifest if line.startswith("version:")] != ['version: "2.4.7"']:
        raise ValueError("Expected ESP-SR 2.4.7")
    license_data = (component / "LICENSE").read_bytes()
    if hashlib.sha256(license_data).hexdigest() != LICENSE_SHA256:
        raise ValueError("Unexpected ESP-SR license")
    directory = component / "model/wakenet_model" / MODEL
    if sorted(p.name for p in directory.iterdir()) != sorted(FILES):
        raise ValueError("Unexpected WakeNet file list")
    header = struct.pack("<I32sI", 1, MODEL.encode(), len(FILES))
    start = len(header) + 40 * len(FILES)
    payload = b""
    for name in FILES:
        path = directory / name
        if path.is_symlink() or not path.is_file():
            raise ValueError("Expected regular model files")
        data = path.read_bytes()
        header += struct.pack("<32sII", name.encode(), start + len(payload), len(data))
        payload += data
    packed = header + payload
    if hashlib.sha256(packed).hexdigest() != PACK_SHA256:
        raise ValueError("Unexpected WakeNet model SHA-256")
    return packed, license_data.decode("utf-8")


def generate(component, dest):
    packed, _ = pack(component)
    with dest.open("w", encoding="ascii") as header:
        header.write("alignas(16) static constexpr unsigned char kPassportModel[] = {\n")
        for i in range(0, len(packed), 16):
            header.write(", ".join(map(str, packed[i:i + 16])) + ",\n")
        header.write("};\n")


if __name__ == "__main__":
    generate(Path(sys.argv[1]), Path(sys.argv[2]))
