#!/usr/bin/env python3
"""Write a PyInstaller --version-file so SkyslampWhisper.exe carries its version.

The version is read from APP_VERSION in src/utils.py (single source of truth).
Usage: python scripts/make_version_info.py <output.txt>
"""
import os
import re
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))


def app_version():
    with open(os.path.join(ROOT, 'src', 'utils.py'), encoding='utf-8') as f:
        m = re.search(r"^APP_VERSION\s*=\s*'([^']+)'", f.read(), re.M)
    return m.group(1) if m else '0.0.0'


def main():
    out = sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, '_build', 'version_info.txt')
    version = app_version()
    parts = version.split('-')[0].split('+')[0].split('.')[:3]
    nums = [int(p) for p in parts if p.isdigit()]
    while len(nums) < 3:
        nums.append(0)
    filevers = tuple(nums + [0])
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    content = f"""VSVersionInfo(
  ffi=FixedFileInfo(
    filevers={filevers},
    prodvers={filevers},
    mask=0x3f,
    flags=0x0,
    OS=0x40004,
    fileType=0x1,
    subtype=0x0,
    date=(0, 0)
  ),
  kids=[
    StringFileInfo([
      StringTable('040904B0', [
        StringStruct('CompanyName', 'Skyslamp'),
        StringStruct('FileDescription', 'Skyslamp Whisper'),
        StringStruct('FileVersion', '{version}'),
        StringStruct('InternalName', 'SkyslampWhisper'),
        StringStruct('LegalCopyright', 'GPL-3.0 - based on WhisperWriter by Savannah Bell'),
        StringStruct('OriginalFilename', 'SkyslampWhisper.exe'),
        StringStruct('ProductName', 'Skyslamp Whisper'),
        StringStruct('ProductVersion', '{version}')
      ])
    ]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])
  ]
)
"""
    with open(out, 'w', encoding='utf-8') as f:
        f.write(content)
    print(out)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
