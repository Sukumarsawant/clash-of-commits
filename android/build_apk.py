"""Build the War Room overlay APK without Gradle (Android SDK build-tools + JDK only).

    python android/build_apk.py            -> android/build/coc-war-room.apk
    python android/build_apk.py --install  -> also installs it on LDPlayer instance 0 (ldconsole)

Needs: JDK 17+ on PATH, Android SDK with platforms;android-34 and build-tools;34.0.0
(ANDROID_HOME or %LOCALAPPDATA%/Android/Sdk), and Pillow (for the launcher icon).
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
BUILD = HERE / "build"
SDK = Path(os.environ.get("ANDROID_HOME") or os.environ.get("ANDROID_SDK_ROOT")
           or Path(os.environ.get("LOCALAPPDATA", "")) / "Android" / "Sdk")
BT = SDK / "build-tools" / "34.0.0"
ANDROID_JAR = SDK / "platforms" / "android-34" / "android.jar"
LDCONSOLE = Path(os.environ.get("LDCONSOLE", r"D:\LDPlayer\LDPlayer9\ldconsole.exe"))
PKG = "com.clashofcommits.warroom"


def tool(name: str) -> str:
    for ext in ("", ".exe", ".bat"):
        p = BT / f"{name}{ext}"
        if p.exists():
            return str(p)
    raise SystemExit(f"missing build tool {name} in {BT}")


def run(*args: str) -> None:
    print("  $", " ".join(Path(a).name if i == 0 else a for i, a in enumerate(args))[:160])
    subprocess.run(args, check=True)


def icon(path: Path) -> None:
    """Launcher icon = the overlay's pill: the round wizard logo on amber, with the black ring."""
    from PIL import Image, ImageDraw
    S, OUT = 768, 192                       # drawn 4x and scaled down for smooth edges
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.ellipse((0, 0, S - 1, S - 1), fill=(0, 0, 0, 255))                       # black ring
    ring = round(S * 0.045)
    inner = (ring, ring, S - 1 - ring, S - 1 - ring)
    d.ellipse(inner, fill=(245, 185, 66, 255))                                 # amber disc (#F5B942)
    wiz = Image.open(HERE / "assets" / "wizard1.png").convert("RGBA")
    size = S - 2 * ring - round(S * 0.02)
    wiz = wiz.resize((size, size), Image.LANCZOS)
    mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(mask).ellipse(inner, fill=255)                              # never draw outside the ring
    layer = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    layer.paste(wiz, ((S - size) // 2, (S - size) // 2), wiz)
    img.alpha_composite(Image.composite(layer, Image.new("RGBA", (S, S), (0, 0, 0, 0)), mask))
    path.parent.mkdir(parents=True, exist_ok=True)
    img.resize((OUT, OUT), Image.LANCZOS).save(path)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--install", action="store_true", help="install on LDPlayer (instance 0) and launch")
    args = ap.parse_args()
    if not ANDROID_JAR.exists():
        raise SystemExit(f"android.jar not found at {ANDROID_JAR}. Install: sdkmanager \"platforms;android-34\" \"build-tools;34.0.0\"")
    javac = os.environ.get("JAVAC") or (r"C:\Program Files\Java\jdk-1.8\bin\javac.exe" if Path(r"C:\Program Files\Java\jdk-1.8\bin\javac.exe").exists() else None) or shutil.which("javac") or raise_(SystemExit("javac not on PATH"))
    keytool = shutil.which("keytool") or str(Path(javac).with_name("keytool" + (".exe" if os.name == "nt" else "")))

    shutil.rmtree(BUILD, ignore_errors=True)
    (BUILD / "classes").mkdir(parents=True)
    print("1/6 resources")
    icon(BUILD / "res" / "mipmap" / "ic_launcher.png")
    run(tool("aapt2"), "compile", "-o", str(BUILD / "res.zip"), str(BUILD / "res" / "mipmap" / "ic_launcher.png"))
    run(tool("aapt2"), "link", "-o", str(BUILD / "base.apk"), "-I", str(ANDROID_JAR),
        "--manifest", str(HERE / "AndroidManifest.xml"), "--min-sdk-version", "26", "--target-sdk-version", "28",
        "--version-code", "2", "--version-name", "1.1", str(BUILD / "res.zip"))
    print("2/6 javac")
    gen = BUILD / "gen" / "com" / "clashofcommits" / "warroom"
    gen.mkdir(parents=True)
    ips = host_ips()
    print("   PC addresses baked in as backend candidates:", ips)
    (gen / "HostIps.java").write_text(
        "package com.clashofcommits.warroom;\nfinal class HostIps {\n    static final String[] IPS = {"
        + ", ".join(f'"{ip}"' for ip in ips) + "};\n}\n", encoding="utf-8")
    sources = [str(p) for p in (HERE / "src").rglob("*.java")] + [str(gen / "HostIps.java")]
    run(javac, "-encoding", "UTF-8", "-source", "8", "-target", "8", "-nowarn", "-classpath", str(ANDROID_JAR), "-d", str(BUILD / "classes"), *sources)
    print("3/6 d8")
    classes = [str(p) for p in (BUILD / "classes").rglob("*.class")]
    run(tool("d8"), "--release", "--min-api", "26", "--lib", str(ANDROID_JAR), "--output", str(BUILD), *classes)
    print("4/6 package")
    shutil.copy(BUILD / "base.apk", BUILD / "unaligned.apk")
    with zipfile.ZipFile(BUILD / "unaligned.apk", "a", zipfile.ZIP_DEFLATED) as z:
        z.write(BUILD / "classes.dex", "classes.dex")
        assets_dir = HERE / "assets"
        if assets_dir.is_dir():
            for asset in sorted(assets_dir.rglob("*")):
                if asset.is_file():
                    z.write(asset, f"assets/{asset.relative_to(assets_dir).as_posix()}")
    print("5/6 zipalign")
    run(tool("zipalign"), "-f", "-p", "4", str(BUILD / "unaligned.apk"), str(BUILD / "aligned.apk"))
    print("6/6 sign")
    ks = HERE / "debug.keystore"
    if not ks.exists():
        run(keytool, "-genkeypair", "-keystore", str(ks), "-storepass", "android", "-keypass", "android",
            "-alias", "warroom", "-keyalg", "RSA", "-keysize", "2048", "-validity", "10000",
            "-dname", "CN=Vizzard Debug")
    out = BUILD / "coc-war-room.apk"
    run(tool("apksigner"), "sign", "--ks", str(ks), "--ks-pass", "pass:android", "--key-pass", "pass:android",
        "--out", str(out), str(BUILD / "aligned.apk"))
    run(tool("apksigner"), "verify", str(out))
    print(f"\nAPK: {out} ({out.stat().st_size // 1024} KB)")
    site = HERE.parent / "frontend" / "public"          # the website's Download button serves this file
    if site.exists():
        shutil.copyfile(out, site / "vizzard.apk")
        print(f"copied to {site / 'vizzard.apk'}")

    if args.install:
        if not LDCONSOLE.exists():
            raise SystemExit(f"ldconsole not found at {LDCONSOLE} (set LDCONSOLE)")
        run(str(LDCONSOLE), "installapp", "--index", "0", "--filename", str(out))
        run(str(LDCONSOLE), "runapp", "--index", "0", "--packagename", PKG)
        print("Installed and launched on LDPlayer.")
    return 0


def host_ips() -> list[str]:
    """IPv4 addresses of this PC (the emulator reaches the backend through one of them)."""
    import socket
    ips = set()
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ips.add(info[4][0])
    except OSError:
        pass
    try:  # the address used for outbound traffic
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))
        ips.add(s.getsockname()[0])
        s.close()
    except OSError:
        pass
    return sorted(ip for ip in ips if not ip.startswith(("127.", "169.254.")))


def raise_(e: BaseException):
    raise e


if __name__ == "__main__":
    sys.exit(main())
