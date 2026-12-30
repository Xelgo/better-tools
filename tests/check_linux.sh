#!/usr/bin/env bash
# docker run … ubuntu:VERSION bash tests/check_linux.sh PACKAGES REPORT
# Checks the packages in a clean container that has only the libraries named in docs/starter.md.
# Node.js for the check itself lies in /opt/node, where the programs do not look for it.
set -euo pipefail
packages=$1 report=$2
tests=$(cd "$(dirname "$0")" && pwd)
version=$(. /etc/os-release && echo "$VERSION_ID")
export DEBIAN_FRONTEND=noninteractive PYTHONDONTWRITEBYTECODE=1 PYTHONUTF8=1

command=$(awk -v mark="Ubuntu $version:" 'index($0, mark) { found = 1 } found && /sudo apt install/ { print; exit }' \
  "$tests/../docs/starter.md")
read -r -a names <<<"${command#*sudo apt install}"
[[ ${#names[@]} -gt 0 ]] || { echo "No command for Ubuntu $version in docs/starter.md"; exit 1; }
echo "Documented for Ubuntu $version: ${names[*]}"
apt-get update -qq
apt-get install -qq --yes --no-install-recommends "${names[@]}" >/dev/null

# Before the tools of the check: they could bring a library that the list lacks.
unpacked=$(mktemp -d)
unpack_packages() {
  local archive
  mkdir -p "$unpacked/$2"
  for archive in "$1"/*.zip; do unzip -q "$archive" -d "$unpacked/$2/$(basename "$archive" .zip)"; done
}
unpack_packages "$packages" electron
if [[ -n ${BT_NATIVE_PACKAGES:-} ]]; then unpack_packages "$BT_NATIVE_PACKAGES" rust; fi
missing=0 checked=0
while IFS= read -r -d "" file; do
  [[ $(head -c 4 "$file" | tr -d '\0') == $'\x7fELF' ]] || continue
  checked=$((checked + 1))
  # libffmpeg.so lies next to the IDE, its program finds it by itself.
  if ldd "$file" 2>&1 | grep -E "not found"; then echo "^ $file"; missing=1; fi
done < <(find "$unpacked" -type f -print0)
echo "Programs and libraries checked with ldd: $checked"
[[ $checked -ge 5 && $missing == 0 ]]

apt-get install -qq --yes --no-install-recommends xvfb xauth sudo >/dev/null
# Chromium does not start under root.
useradd --create-home tester
echo "tester ALL=(ALL) NOPASSWD: ALL" >/etc/sudoers.d/tester
mkdir -p "$report"
chown tester "$report"
exec sudo -u tester env BT_NATIVE_PACKAGES="${BT_NATIVE_PACKAGES:-}" BT_SUDO=1 BT_SCREEN="$report/Xvfb_screen0" PYTHONDONTWRITEBYTECODE=1 PYTHONUTF8=1 LANG=C.UTF-8 \
  xvfb-run --auto-servernum --server-args="-screen 0 1600x1000x24 -fbdir $report" \
  /opt/node/bin/node "$tests/check_packages.mjs" "$packages" "$report"
