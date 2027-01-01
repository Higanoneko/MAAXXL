"""为 MaaFwApp 的 CPython 3.13 交叉编译精简 cv2，主机 Python 只生成绑定。"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

from tools.release import vision


def build(source: Path, ndk: Path, work: Path, abi: str, jobs: int) -> None:
    bundle = work / "bundle"
    python = bundle / "prefix/lib/libpython3.13.so"
    numpy = bundle / "site-packages/numpy/_core/include"
    headers = work / "headers/include/python3.13"
    build_dir = work / "cv-build"
    for file in (python, numpy / "numpy/arrayobject.h", headers / "Python.h", ndk / "build/cmake/android.toolchain.cmake"):
        if not file.is_file():
            raise FileNotFoundError(file)
    if subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=source, text=True).strip() != vision.COMMIT:
        raise ValueError("OpenCV 源码版本不匹配")
    disabled = ("UNIFONT OPENCL IPP ITT TBB LAPACK EIGEN AVIF FFMPEG GDAL GDCM GSTREAMER GTK JASPER "
                "JPEG MEDIA_NDK OPENEXR OPENJPEG ORBBEC PROTOBUF TIFF WEBP CAROTENE KLEIDICV")
    options = [
        "-G", "Ninja", "-DCMAKE_BUILD_TYPE=Release", "-DCMAKE_POLICY_VERSION_MINIMUM=3.5",
        f"-DCMAKE_TOOLCHAIN_FILE={ndk.as_posix()}/build/cmake/android.toolchain.cmake",
        f"-DANDROID_ABI={abi}", "-DANDROID_PLATFORM=android-24", "-DANDROID_STL=c++_static",
        "-DANDROID_SUPPORT_FLEXIBLE_PAGE_SIZES=ON", "-DBUILD_SHARED_LIBS=OFF",
        "-DBUILD_LIST=core,imgproc,imgcodecs,python3", "-DBUILD_opencv_python3=ON",
        "-DBUILD_TESTS=OFF", "-DBUILD_PERF_TESTS=OFF", "-DBUILD_EXAMPLES=OFF", "-DBUILD_DOCS=OFF",
        "-DBUILD_opencv_apps=OFF", "-DBUILD_JAVA=OFF", "-DBUILD_ANDROID_PROJECTS=OFF",
        "-DBUILD_ANDROID_EXAMPLES=OFF", "-DINSTALL_ANDROID_EXAMPLES=OFF",
        "-DBUILD_PNG=ON", "-DWITH_PNG=ON", "-DBUILD_ZLIB=ON", "-DCPU_DISPATCH=",
        *(f"-DWITH_{key}=OFF" for key in disabled.split()),
        "-DOPENCV_PYTHON3_INSTALL_PATH=python", "-DOPENCV_SKIP_PYTHON_LOADER=ON", "-DOPENCV_FORCE_PYTHON_LIBS=ON",
        "-DOPENCV_PYTHON_SKIP_DETECTION=ON", "-DPYTHON3_CVPY_SUFFIX=.so",
        "-DPYTHON3_VERSION_MAJOR=3", "-DPYTHON3_VERSION_MINOR=13", "-DPYTHON3INTERP_FOUND=ON",
        f"-DPYTHON_DEFAULT_EXECUTABLE={Path(sys.executable).as_posix()}",
        f"-DPYTHON3_EXECUTABLE={Path(sys.executable).as_posix()}",
        f"-DPYTHON3_LIBRARIES={python.as_posix()}", f"-DPYTHON3_INCLUDE_PATH={headers.as_posix()}",
        f"-DPYTHON3_NUMPY_INCLUDE_DIRS={numpy.as_posix()}",
    ]
    subprocess.run(["cmake", "-S", source, "-B", build_dir, *options], check=True)
    subprocess.run(["cmake", "--build", build_dir, "--target", "opencv_python3", "--parallel", str(jobs)],
                   check=True)
    binary, = build_dir.rglob("cv2.so")
    destination = work / "cv2.so"
    shutil.copyfile(binary, destination)
    llvm, = (ndk / "toolchains/llvm/prebuilt").glob("*/bin")
    suffix = ".exe" if sys.platform == "win32" else ""
    subprocess.run([llvm / f"llvm-strip{suffix}", "--strip-unneeded", destination], check=True)
    output = subprocess.check_output([llvm / f"llvm-readelf{suffix}", "-d", "--dyn-syms", destination], text=True)
    if "PyInit_cv2" not in output or "[libpython3.13.so]" not in output or "[libopencv" in output:
        raise ValueError("OpenCV 绑定入口或动态依赖不正确")
    print(destination, destination.stat().st_size)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("ndk", type=Path)
    parser.add_argument("work", type=Path)
    parser.add_argument("abi", choices=["arm64-v8a", "x86_64"])
    parser.add_argument("--jobs", type=int, default=3)
    args = parser.parse_args()
    build(args.source.resolve(), args.ndk.resolve(), args.work.resolve(), args.abi, args.jobs)
