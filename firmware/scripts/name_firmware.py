# PlatformIO post-build step: copies the firmware to dist/smartknob-view-<version>.bin,
# the file name the Home Assistant integration looks for in <config>/smartknob_firmware/.
import re
import shutil
from pathlib import Path

Import("env")  # noqa: F821 - provided by PlatformIO


def copy_firmware(source, target, env):
    version = "0.0.0"
    for flag in env.get("CPPDEFINES", []):
        if isinstance(flag, (list, tuple)) and flag[0] == "SK_FW_VERSION":
            version = re.sub(r'[\\"]', "", str(flag[1]))
    dist = Path(env.subst("$PROJECT_DIR")) / "dist"
    dist.mkdir(exist_ok=True)
    out = dist / f"smartknob-view-{version}.bin"
    shutil.copyfile(str(target[0]), out)
    print(f"Firmware for Home Assistant: {out}")
    print("Copy it to the 'smartknob_firmware' folder in your Home Assistant config to install it from HA.")


env.AddPostAction("$BUILD_DIR/${PROGNAME}.bin", copy_firmware)  # noqa: F821
