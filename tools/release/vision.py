"""便携版只使用 OpenCV 的 NumPy 绑定、图像处理和 PNG 编解码。"""

from importlib import metadata
import os
from pathlib import Path
import shutil
import subprocess
import sys


REPO = "opencv/opencv"
TAG = "5.0.0"
COMMIT = "40738fb16ceddb5fb3fea747585f7ce6abb0605b"
LICENSES = {
    "OpenCV.txt": "LICENSE",
    "libpng.txt": "3rdparty/libpng/LICENSE",
    "zlib.txt": "3rdparty/zlib/LICENSE",
}
FILES = ("cv2.pyd", *LICENSES)
INPUTS = (Path(__file__),)


def abi() -> str:
    cv = metadata.version("opencv-python")
    if not cv.startswith(TAG + "."):
        raise RuntimeError(f"运行环境为 opencv-python {cv}，请同步便携版源码版本 {TAG}")
    return f"{sys.implementation.cache_tag}-{metadata.version('numpy')}-{cv}"


def generator() -> str:
    locator = Path(os.environ["ProgramFiles(x86)"]) / "Microsoft Visual Studio/Installer/vswhere.exe"
    version = subprocess.check_output([locator, "-latest", "-products", "*", "-requires",
                                       "Microsoft.VisualStudio.Component.VC.Tools.x86.x64", "-property",
                                       "installationVersion"], text=True).strip()
    names = {"17": "Visual Studio 17 2022", "18": "Visual Studio 18 2026"}
    if version.split(".")[0] not in names:
        raise RuntimeError("需要 Visual Studio 2022 或 2026 的 x64 C++ 生成工具")
    return names[version.split(".")[0]]


def options() -> list[str]:
    import numpy

    base = Path(sys.base_prefix)
    library = base / "libs" / f"python{sys.version_info.major}{sys.version_info.minor}.lib"
    disabled = ("UNIFONT OPENCL IPP ITT DIRECTX LAPACK EIGEN AVIF FFMPEG GDAL GDCM GSTREAMER GTK "
                "JASPER JPEG MSMF OPENEXR OPENJPEG ORBBEC PROTOBUF TIFF WEBP WIN32UI")
    return [
        "-DBUILD_LIST=core,imgproc,imgcodecs,python3",
        "-DBUILD_SHARED_LIBS=OFF", "-DBUILD_WITH_STATIC_CRT=ON",
        "-DBUILD_TESTS=OFF", "-DBUILD_PERF_TESTS=OFF", "-DBUILD_EXAMPLES=OFF",
        "-DBUILD_opencv_apps=OFF", "-DBUILD_JAVA=OFF", "-DBUILD_DOCS=OFF",
        "-DBUILD_PNG=ON", "-DBUILD_ZLIB=ON", "-DWITH_PNG=ON",
        "-DCPU_BASELINE=SSE3", "-DCPU_DISPATCH=AVX2", "-DOPENCV_SKIP_PYTHON_LOADER=ON",
        *(f"-DWITH_{feature}=OFF" for feature in disabled.split()),
        f"-DPYTHON3_EXECUTABLE={Path(sys.executable).as_posix()}",
        f"-DPYTHON3_LIBRARY={library.as_posix()}",
        f"-DPYTHON3_INCLUDE_DIR={base.as_posix()}/include",
        f"-DPYTHON3_NUMPY_INCLUDE_DIRS={Path(numpy.get_include()).as_posix()}",
    ]


def build(source: Path, output: Path) -> None:
    build_dir = source.parent / "build"
    subprocess.run(["cmake", "-S", source, "-B", build_dir, "-G", generator(), "-A", "x64",
                    *options()], check=True)
    subprocess.run(["cmake", "--build", build_dir, "--config", "Release", "--target", "opencv_python3",
                    "--parallel", "2", "--", "/p:CL_MPCount=3"], check=True)
    extension, = (build_dir / "lib/python3/Release").glob("cv2*.pyd")
    shutil.copyfile(extension, output / "cv2.pyd")
    for dest, name in LICENSES.items():
        shutil.copyfile(source / name, output / dest)
