"""Run with Python 3 to build the desktop simulator libraries locally.

Requires Git and CMake. Windows and Linux also require GNU GCC
(Windows: x86_64-posix-seh MinGW-w64). macOS uses Apple Clang because
SDL requires -fobjc-arc, which GNU GCC does not implement. Set
CMAKE_GENERATOR to override the default generator. Use .simu_env as
CMAKE_PREFIX_PATH in simulator builds.
"""

import os
from pathlib import Path
import re
import shutil
import subprocess
import sys


PREFIX = Path(__file__).resolve().parents[1] / ".simu_env"
PACKAGES = (
    ("libsdl-org/SDL", "release-3.2.28", [
        "SDL_INSTALL=ON", "SDL_SHARED=ON", "SDL_STATIC=OFF",
        "SDL_TEST_LIBRARY=OFF", "SDL_TESTS=OFF", "SDL_EXAMPLES=OFF",
    ]),
    ("freetype/freetype", "VER-2-13-3", [
        "FT_DISABLE_HARFBUZZ=ON", "FT_DISABLE_BZIP2=ON",
        "FT_DISABLE_BROTLI=ON", "FT_DISABLE_PNG=ON", "FT_REQUIRE_ZLIB=OFF",
    ]),
    ("libsdl-org/SDL_ttf", "release-3.2.2", [
        "SDLTTF_INSTALL=ON", "SDLTTF_VENDORED=OFF", "SDLTTF_SAMPLES=OFF",
        "SDLTTF_HARFBUZZ=OFF", "SDLTTF_PLUTOSVG=OFF",
        f"SDL3_DIR={PREFIX.as_posix()}/lib/cmake/SDL3",
        f"FREETYPE_ROOT={PREFIX.as_posix()}",
    ]),
)


def run(*args):
    subprocess.run(args, check=True)


def probe(*args):
    return subprocess.check_output(
        args, input=b"", stderr=subprocess.STDOUT,
        env={**os.environ, "LC_ALL": "C"},
    ).decode(errors="replace").strip()


def gnu_gcc_version(gcc):
    try:
        info = probe(gcc, "-v").splitlines()
    except (OSError, subprocess.CalledProcessError):
        return None, []
    version = next((line for line in info if line.startswith("gcc version ")), None)
    return version, info


def supports_objc_arc(clang):
    result = subprocess.run(
        [clang, "-fobjc-arc", "-x", "objective-c", "-c", "-", "-o", os.devnull],
        input=b"int main(void){return 0;}\n",
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    return result.returncode == 0


def apple_clang():
    clang = shutil.which("clang")
    if not clang:
        raise RuntimeError("Install Xcode or the Command Line Tools so clang is on PATH.")
    clang = Path(clang).absolute().as_posix()
    if not supports_objc_arc(clang):
        raise RuntimeError(
            "Apple Clang with -fobjc-arc is required on macOS. "
            f"Found: {clang}"
        )
    print(f"{probe(clang, '--version').splitlines()[0]} [{clang}]")
    return clang


def check_environment():
    if not shutil.which("cmake"):
        raise RuntimeError("Install and add to PATH: cmake")
    print(probe("cmake", "--version").splitlines()[0])

    if sys.platform == "darwin":
        return apple_clang()

    gcc = shutil.which("gcc")
    if not gcc:
        raise RuntimeError("Install and add to PATH: gcc")
    gcc = Path(gcc).absolute().as_posix()
    version, info = gnu_gcc_version(gcc)
    if not version:
        raise RuntimeError(f"GNU GCC required. Check PATH: {gcc}")
    print(f"{version} [{gcc}]")
    if os.name == "nt":
        target = probe(gcc, "-dumpmachine")
        threads = next((line for line in info if line.startswith("Thread model:")), "unknown")
        macros = probe(gcc, "-dM", "-E", "-x", "c", "-").splitlines()
        seh = "#define __SEH__ 1" in macros
        if not (target.startswith("x86_64-") and "mingw" in target
                and threads == "Thread model: posix" and seh):
            raise RuntimeError(
                "Windows requires MinGW-w64 GCC x86_64-posix-seh. "
                f"Detected {target}, {threads}, SEH={seh}. Check PATH."
            )
    return gcc


def installation_issue(repo, tag):
    # FreeType's pkg-config version is its ABI version, so read release macros.
    if repo == "freetype/freetype":
        lib = "freetype"
        header = "freetype2/ft2build.h"
        version_header = "freetype2/freetype/freetype.h"
        keys = ("FREETYPE_MAJOR", "FREETYPE_MINOR", "FREETYPE_PATCH")
        expected = tag[4:].replace("-", ".")
    else:
        ttf = repo == "libsdl-org/SDL_ttf"
        lib = "SDL3_ttf" if ttf else "SDL3"
        header = "SDL3_ttf/SDL_ttf.h" if ttf else "SDL3/SDL.h"
        version_header = header if ttf else "SDL3/SDL_version.h"
        prefix = "SDL_TTF" if ttf else "SDL"
        keys = [f"{prefix}_{part}_VERSION" for part in ("MAJOR", "MINOR", "MICRO")]
        expected = tag[8:]

    required = [f"include/{header}", f"include/{version_header}"]
    if os.name == "nt":
        dll = "libfreetype" if lib == "freetype" else lib
        required.extend([f"bin/{dll}.dll", f"lib/lib{lib}.dll.a"])
    else:
        suffix = "dylib" if sys.platform == "darwin" else "so"
        required.append(f"lib/lib{lib}.{suffix}")
    for relative in required:
        path = PREFIX / relative
        if not path.is_file() or not path.stat().st_size:
            return f"missing or empty {relative}"

    contents = (PREFIX / "include" / version_header).read_text(encoding="utf-8")
    macros = dict(re.findall(r"(?m)^\s*#define[ \t]+(\w+)[ \t]+(\d+)\b", contents))
    actual = ".".join(macros.get(key, "?") for key in keys)
    if actual != expected:
        return f"found {actual}, expected {expected}"
    return None


def compiler_arguments(cc, objc=False):
    arguments = [f"-DCMAKE_C_COMPILER={cc}"]
    # FreeType and SDL_ttf are C projects. Only SDL enables Objective-C.
    if sys.platform == "darwin" and objc:
        arguments.append(f"-DCMAKE_OBJC_COMPILER={cc}")
    return arguments


def main():
    cc = check_environment()
    sources = PREFIX / "src"
    sources.mkdir(parents=True, exist_ok=True)
    generator = []
    if os.name == "nt":
        name = os.getenv("CMAKE_GENERATOR") or "MinGW Makefiles"
        if name.startswith("Visual Studio"):
            raise RuntimeError("Choose a GCC-compatible CMAKE_GENERATOR such as Ninja.")
        generator = ["-G", name]
    compiler_dir = "clang" if sys.platform == "darwin" else "gcc"

    for repo, tag, options in PACKAGES:
        name = repo.split("/")[-1] + "-" + tag
        issue = installation_issue(repo, tag)
        if issue is None:
            print(f"Skipping {name} (already installed)")
            continue
        source = sources / name
        # Keep compiler changes from resetting cached CMake install options.
        build = PREFIX / "build" / compiler_dir / name
        print(f"Installing {name} ({issue})", flush=True)
        if not (source / ".git").is_dir():
            run("git", "clone", "--depth", "1", "--branch", tag,
                f"https://github.com/{repo}.git", source)
        run("cmake", "-S", source, "-B", build, *generator,
            *compiler_arguments(cc, objc=(repo == "libsdl-org/SDL")),
            "-DCMAKE_DISABLE_PRECOMPILE_HEADERS=ON",
            "-DCMAKE_BUILD_TYPE=Release", "-DBUILD_SHARED_LIBS=ON",
            "-DCMAKE_INSTALL_LIBDIR=lib", "-DCMAKE_POLICY_VERSION_MINIMUM=3.5",
            f"-DCMAKE_INSTALL_PREFIX={PREFIX.as_posix()}",
            f"-DCMAKE_PREFIX_PATH={PREFIX.as_posix()}",
            *("-D" + option for option in options))
        run("cmake", "--build", build, "--config", "Release", "--parallel",
            os.getenv("CMAKE_BUILD_PARALLEL_LEVEL") or "4")
        run("cmake", "--install", build, "--config", "Release")

        issue = installation_issue(repo, tag)
        if issue:
            raise RuntimeError(f"{name}: {issue}")
    print(f"Simulator libraries installed in {PREFIX}")


if __name__ == "__main__":
    try:
        main()
    except (OSError, RuntimeError, subprocess.CalledProcessError) as error:
        sys.exit(f"Installation failed: {error}")
