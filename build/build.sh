#!/bin/bash
# Builds "build/out/Clip Desk Setup.exe" on Linux. Needs: mingw-w64, nsis, unzip, curl and pip.
set -euo pipefail
cd "$(dirname "$0")"
PYTHON=3.13.17 WEBVIEW2=1.0.4443.33 VCRUNTIME=14.51.36231
mkdir -p get out

# downloads, kept in build/get so the next build is quicker
[ -f get/python.zip ] || curl -fsSL -o get/python.zip "https://api.nuget.org/v3-flatcontainer/python/$PYTHON/python.$PYTHON.nupkg"
[ -f get/webview2.zip ] || curl -fsSL -o get/webview2.zip "https://api.nuget.org/v3-flatcontainer/microsoft.web.webview2/$WEBVIEW2/microsoft.web.webview2.$WEBVIEW2.nupkg"
win="--only-binary=:all: --platform win_amd64 --python-version 3.13 --implementation cp"
[ -d get/packages ] || python3 -m pip download -q $win -r windows-packages.txt -d get/packages
[ -d get/vc ] || python3 -m pip download -q $win --no-deps "msvc-runtime==$VCRUNTIME" -d get/vc
rm -rf get/py get/sdk get/msvc out/files
unzip -q get/python.zip -d get/py
unzip -q get/webview2.zip -d get/sdk
unzip -q get/vc/*.whl -d get/msvc

# the app
mkdir -p out/files
cp -r ../app/{app.py,engine.py,README.txt,web,assets} out/files
echo "This file tells Clip Desk that it was installed, so it keeps your data in your own account." > out/files/installed.txt

# the Windows Python it runs on, without the parts it doesn't use
cp -r get/py/tools out/files/runtime
(
  cd out/files/runtime
  rm -rf include libs Lib/{ensurepip,idlelib,tkinter,turtledemo,test} Lib/site-packages/*
  for w in ../../../get/packages/*.whl; do unzip -q -o "$w" -d Lib/site-packages; done
  rm -rf Lib/site-packages/*.data Lib/site-packages/onnxruntime/{tools,transformers,quantization} Lib/site-packages/sherpa_onnx/include
  rm -f Lib/site-packages/cv2/opencv_videoio_ffmpeg*.dll
  find . -name __pycache__ -prune -exec rm -rf {} +
  find . \( -name tests -o -name "*.lib" -o -name "*.pyi" \) -prune -exec rm -rf {} +
  cp ../../../get/msvc/msvc_runtime-*.data/data/msvcp140*.dll ../../../get/msvc/msvc_runtime-*.data/data/Scripts/vcruntime140*.dll .
  cp ../../../get/sdk/build/native/x64/WebView2Loader.dll .
  cp ../../../get/sdk/LICENSE.txt WebView2-LICENSE.txt
  printf 'Lib\r\nDLLs\r\nLib\\site-packages\r\n..\r\n' > python313._pth
)

# Clip Desk.exe
(
  cd ../launcher
  x86_64-w64-mingw32-windres app.rc ../build/out/app.o
  x86_64-w64-mingw32-g++ -std=c++17 -O2 -s -DUNICODE -D_UNICODE -municode -mwindows -static -I. \
    -I ../build/get/sdk/build/native/include main.cpp ../build/out/app.o -o "../build/out/files/Clip Desk.exe" \
    -lole32 -luuid -lws2_32 -ldwmapi -lshell32 -lgdi32
)

makensis -V2 setup.nsi
ls -lh "out/Clip Desk Setup.exe"
