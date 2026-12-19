#!/bin/sh
set -eu
: "${SDK_INCLUDE:?Set SDK_INCLUDE to the directory containing the ailia SDK headers}"
: "${LD_LIBRARY_PATH:?Set LD_LIBRARY_PATH to the ailia SDK library directories}"
set --
old="$IFS"
IFS=:
for dir in $LD_LIBRARY_PATH; do set -- "$@" "-L$dir"; done
IFS="$old"
"${CXX:-c++}" -std=c++17 -O2 -shared -fPIC -I"$SDK_INCLUDE" agent/bridge.cpp "$@" \
    -Wl,-z,defs -lailia_speech -lailia_voice -lailia_audio -lailia_tokenizer -lailia \
    -o agent/bridge.so
