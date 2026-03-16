#!/bin/bash
set -e

VERSION=$(cat build/version.txt 2>/dev/null || echo "0.0.0")
echo "=== Building campfire v${VERSION} for itch.io ==="

rm -rf build/web build/web-cache build.zip

echo "Running pygbag..."
python3 -m pygbag --build .

echo "Packaging build/web into build.zip..."
cd build/web
zip -r ../../build.zip .
cd ../..

echo ""
echo "=== Done! ==="
echo "Upload build.zip to itch.io as an HTML5 game."
echo "Set viewport to 1280x720 and enable SharedArrayBuffer."
