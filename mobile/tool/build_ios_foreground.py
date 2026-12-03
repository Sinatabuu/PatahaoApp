"""Build and check Pata Hao's foreground-only iOS IPA on macOS."""
import argparse
import os
from pathlib import Path
import plistlib
import re
import shutil
import subprocess
import tempfile
import zipfile
import json

VERSION = "2.4.4"
NATIVE = Path("darwin/geolocator_apple")
FLAG = "BYPASS_PERMISSION_LOCATION_ALWAYS"
BLOCK = """#if TARGET_OS_IOS
    locationManager.allowsBackgroundLocationUpdates = allowBackgroundLocationUpdates
    && [GeolocationHandler shouldEnableBackgroundLocationUpdates];
    locationManager.showsBackgroundLocationIndicator = showBackgroundLocationIndicator;
#endif"""
FORBIDDEN = (
    b"requestAlwaysAuthorization",
    b"NSLocationAlwaysAndWhenInUseUsageDescription",
    b"setAllowsBackgroundLocationUpdates",
    b"setShowsBackgroundLocationIndicator",
)


def replace_once(path, old, new):
    source = path.read_text()
    if source.count(old) != 1:
        raise SystemExit(f"Unexpected plugin source in {path}; stopping before build.")
    path.write_text(source.replace(old, new, 1))


def prepare(source, destination):
    shutil.copytree(source, destination)
    native = destination / NATIVE
    if not re.search(r"(?m)^version:\s*2\.4\.4\s*$", (destination / "pubspec.yaml").read_text()):
        raise SystemExit(f"Expected geolocator_apple {VERSION}.")
    replace_once(
        native / "Package.swift",
        f'let bypassLocationAlways = ProcessInfo.processInfo.environment["{FLAG}"] == "1" ? "1" : "0"',
        'let bypassLocationAlways = "1"',
    )
    replace_once(
        native / "Sources/geolocator_apple/Handlers/GeolocationHandler.m",
        BLOCK,
        "#if TARGET_OS_IOS && !BYPASS_PERMISSION_LOCATION_ALWAYS" + BLOCK[len("#if TARGET_OS_IOS"):],
    )


def verify(ipa, build_number):
    with zipfile.ZipFile(ipa) as archive:
        base = "Payload/Runner.app/"
        info = plistlib.loads(archive.read(base + "Info.plist"))
        if (info["CFBundleIdentifier"], info["CFBundleShortVersionString"], info["CFBundleVersion"]) != (
            "com.Patahao", "2.0.0", build_number
        ):
            raise SystemExit("Unexpected app identifier, version, or build number.")
        if not info.get("NSLocationWhenInUseUsageDescription", "").strip():
            raise SystemExit("Missing foreground location explanation.")
        if "location" in info.get("UIBackgroundModes", []):
            raise SystemExit("Unexpected location background mode.")
        executable = base + info["CFBundleExecutable"]
        archive.getinfo(executable)
        failures = []
        for name in archive.namelist():
            if name.startswith(base) and not name.endswith("/"):
                contents = archive.read(name)
                failures.extend(f"{name}: {term.decode()}" for term in FORBIDDEN if term in contents)
        if failures:
            raise SystemExit("Always/background location references remain:\n" + "\n".join(failures))
    print(f"IPA check passed: {ipa} (2.0.0 build {build_number})", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build-number", default="27")
    args = parser.parse_args()
    if not args.build_number.isdecimal():
        parser.error("--build-number must be numeric")
    os.chdir(Path(__file__).resolve().parent.parent)
    override = Path("pubspec_overrides.yaml")
    if override.exists() or override.is_symlink():
        raise SystemExit("pubspec_overrides.yaml already exists; move it aside before running this build.")
    flutter = Path.home() / "development/flutter/bin/flutter"
    cache = Path(os.environ.get("PUB_CACHE", Path.home() / ".pub-cache"))
    source = cache / "hosted/pub.dev" / f"geolocator_apple-{VERSION}"
    if not source.is_dir():
        raise SystemExit(f"Missing {source}; install geolocator_apple {VERSION} in the pub cache first.")
    lock = Path("pubspec.lock")
    saved_lock = lock.read_bytes()
    with tempfile.TemporaryDirectory(prefix="patahao-ios-") as directory:
        destination = Path(directory) / "geolocator_apple"
        prepare(source, destination)
        subprocess.run([flutter, "clean"], check=True)
        with override.open("x") as handle:
            handle.write("dependency_overrides:\n  geolocator_apple:\n    path: " + json.dumps(str(destination)) + "\n")
        try:
            subprocess.run([
                flutter, "build", "ipa", "--release", "--build-name=2.0.0",
                f"--build-number={args.build_number}",
                "--dart-define=PATAHAO_API_BASE_URL=https://patahaoapp-production.up.railway.app",
            ], check=True)
            ipas = list(Path("build/ios/ipa").glob("*.ipa"))
            if len(ipas) != 1:
                raise SystemExit("Expected exactly one exported IPA in build/ios/ipa.")
            verify(ipas[0], args.build_number)
        finally:
            override.unlink()
            lock.write_bytes(saved_lock)


if __name__ == "__main__":
    main()
