#!/usr/bin/env bash
# Tests the native starter and builds it for tests/ide/test_starter_contract.py.
set -euo pipefail
if [[ $RUNNER_OS == Linux ]]; then
  sudo apt-get update
  sudo apt-get install --yes --no-install-recommends libwebkit2gtk-4.1-dev libgtk-3-dev
fi
target="$RUNNER_TEMP/starter-target"
cargo test --locked --manifest-path starter/native/Cargo.toml --target-dir "$target"
cargo build --locked --manifest-path starter/native/Cargo.toml --target-dir "$target"
echo "BT_STARTER=$target/debug/bt-starter" >>"$GITHUB_ENV"
