#!/bin/bash
# Native parts of a 32-bit ARM Android build, in WSL. Run as root.
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive
REPO=/mnt/d/Projects/Dannify
OUT=$REPO/android/native
HOME_DIR=/root/tv32
mkdir -p "$HOME_DIR" "$OUT/wheels"
cd "$HOME_DIR"

echo "== tools"
apt-get update -qq >/dev/null
apt-get install -y -qq cmake make curl unzip gcc pkg-config python3 file >/dev/null

if [ ! -d android-ndk-r28c ]; then
  curl -fsSL --retry 6 -o ndk.zip https://dl.google.com/android/repository/android-ndk-r28c-linux.zip
  unzip -q ndk.zip && rm ndk.zip
fi
export ANDROID_NDK_HOME=$HOME_DIR/android-ndk-r28c
TOOLS=$ANDROID_NDK_HOME/toolchains/llvm/prebuilt/linux-x86_64/bin

if [ ! -x /root/.cargo/bin/cargo ]; then
  curl -fsSL https://sh.rustup.rs | sh -s -- -y --profile minimal >/dev/null
fi
export PATH=/root/.cargo/bin:$PATH
rustup target add armv7-linux-androideabi >/dev/null

echo "== programs"
bash "$REPO/packaging/android/build-qjs.sh" armeabi-v7a "$OUT"
bash "$REPO/packaging/android/build-media.sh" armeabi-v7a "$OUT"

echo "== Python for linking"
V=3.11.17-0
curl -fsSL --retry 6 -o target.zip "https://repo.maven.apache.org/maven2/com/chaquo/python/target/$V/target-$V-armeabi-v7a.zip"
rm -rf target && mkdir target && unzip -q target.zip -d target
LIBDIR=$(dirname "$(find target -name 'libpython3.11.so' | head -1)")
LIBDIR=$HOME_DIR/$LIBDIR
echo "libpython in $LIBDIR"

echo "== pydantic-core"
PC=2.46.4
URL=$(python3 -c "
import json,urllib.request
d=json.load(urllib.request.urlopen('https://pypi.org/pypi/pydantic-core/$PC/json'))
print([u['url'] for u in d['urls'] if u['packagetype']=='sdist'][0])")
curl -fsSL --retry 6 -o pc.tar.gz "$URL"
rm -rf pc && mkdir pc && tar xzf pc.tar.gz -C pc --strip-components 1
cd pc
export PYO3_CROSS_PYTHON_VERSION=3.11
export CARGO_TARGET_ARMV7_LINUX_ANDROIDEABI_LINKER=$TOOLS/armv7a-linux-androideabi24-clang
export CC_armv7_linux_androideabi=$TOOLS/armv7a-linux-androideabi24-clang
export AR_armv7_linux_androideabi=$TOOLS/llvm-ar
export RUSTFLAGS="--cap-lints=allow -C link-arg=-L$LIBDIR -C link-arg=-lpython3.11 -C link-arg=-Wl,-z,max-page-size=16384"
cargo build --release --target armv7-linux-androideabi --lib --features pyo3/extension-module 2>&1 | tail -3
SO=target/armv7-linux-androideabi/release/lib_pydantic_core.so
"$TOOLS/llvm-strip" "$SO"
python3 - "$SO" "$OUT/wheels" "$PC" <<'EOF'
import base64, hashlib, pathlib, sys, zipfile
so, out, ver = sys.argv[1:]
tag = 'cp311-cp311-android_24_armeabi_v7a'
dist = f'pydantic_core-{ver}.dist-info'
files = {}
for p in pathlib.Path('python/pydantic_core').rglob('*'):
    if p.is_file() and p.suffix in ('.py', '.pyi') or p.name == 'py.typed':
        files[p.relative_to('python').as_posix()] = p.read_bytes()
files['pydantic_core/_pydantic_core.so'] = pathlib.Path(so).read_bytes()
files[f'{dist}/METADATA'] = f'Metadata-Version: 2.1\nName: pydantic-core\nVersion: {ver}\nRequires-Dist: typing-extensions>=4.14.1\n'.encode()
files[f'{dist}/WHEEL'] = f'Wheel-Version: 1.0\nGenerator: dannify\nRoot-Is-Purelib: false\nTag: {tag}\n'.encode()
rec = []
for n, b in files.items():
    h = base64.urlsafe_b64encode(hashlib.sha256(b).digest()).rstrip(b'=').decode()
    rec.append(f'{n},sha256={h},{len(b)}')
rec.append(f'{dist}/RECORD,,')
files[f'{dist}/RECORD'] = ('\n'.join(rec) + '\n').encode()
path = pathlib.Path(out) / f'pydantic_core-{ver}-{tag}.whl'
with zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED) as z:
    for n, b in files.items():
        z.writestr(n, b)
print(path, path.stat().st_size)
EOF
ls -la "$OUT/armeabi-v7a" "$OUT/wheels"
echo "== ALL DONE"
