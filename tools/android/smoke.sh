#!/usr/bin/env bash
# 仅在 Actions 的临时模拟器中运行。无游戏、无用户数据、无需授权 Shizuku。
set -euo pipefail
[[ ${GITHUB_ACTIONS:-} == true && ${RUNNER_ENVIRONMENT:-} == github-hosted ]]
adb_ci=(adb -s emulator-5554)
[[ $("${adb_ci[@]}" shell getprop ro.kernel.qemu | tr -d '\r') == 1 ]]
package=io.github.higanoneko.maaxxl
apk="signed/MAAXXL-android-x86_64-$TAG.apk"
"${adb_ci[@]}" install "$apk"
"${adb_ci[@]}" shell am start -W -n "$package/com.aliothmoon.maafw.MainActivity"
sleep 5
"${adb_ci[@]}" shell pidof "$package"

# 同一个安装包中的运行时、原生库、资源和 Agent，独立验证加载和握手。
stage=$(mktemp -d "$RUNNER_TEMP/smoke.XXXXXX")
unzip -q "$apk" 'assets/agent/bundle.zip' 'assets/pi.zip' 'lib/x86_64/*' -d "$stage"
unzip -q "$stage/assets/agent/bundle.zip" -d "$stage"
unzip -q "$stage/assets/pi.zip" -d "$stage/project"
cp tools/verify_install.py "$stage/project/"
root=/data/local/tmp/maaxxl-ci
"${adb_ci[@]}" shell mkdir "$root"
"${adb_ci[@]}" push "$stage/x86_64" "$stage/lib" "$stage/project" "$root/"
"${adb_ci[@]}" shell 'set -eu
root=/data/local/tmp/maaxxl-ci
cd "$root/project"
base="$root/x86_64"
chmod 755 "$base/bin/python3"
export PATH="$base/bin:$PATH"
export PYTHONHOME="$base/prefix"
export PYTHONPATH="$base/site-packages/pure.zip:$base/site-packages"
export PYTHONDONTWRITEBYTECODE=1
export MAAFW_BINARY_PATH="$root/lib/x86_64"
export LD_LIBRARY_PATH="$base/prefix/lib:$base/site-packages/chaquopy/lib:$MAAFW_BINARY_PATH"
export TMPDIR="$root"
export HOME="$root"
export OPENBLAS_NUM_THREADS=1
python3 -c "import cv2, numpy as np; print(cv2.__version__, np.__version__); assert cv2.imread(\"MAAXXL.png\").shape == (256,256,3)"
python3 verify_install.py . --inside'
