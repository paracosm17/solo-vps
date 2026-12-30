#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

unsupported_controller() {
  echo "Проверьте ОС контроллера. Check the controller OS. 请检查控制器的操作系统。" >&2
  echo "Ubuntu 26.04 LTS (resolute) / 24.04 LTS (noble) / Debian 13 (trixie, amd64)" >&2
  exit 2
}

[[ -r /etc/os-release ]] || unsupported_controller

# shellcheck disable=SC1091
source /etc/os-release
case "${ID:-}:${VERSION_ID:-}:${VERSION_CODENAME:-}" in
  ubuntu:26.04:resolute|ubuntu:24.04:noble) ;;
  debian:13:trixie)
    [[ "$(uname -m)" == x86_64 && "$(dpkg --print-architecture)" == amd64 ]] || unsupported_controller
    ;;
  *) unsupported_controller ;;
esac

if (( EUID == 0 )); then
  APT=(apt-get)
elif command -v sudo >/dev/null 2>&1; then
  APT=(sudo apt-get)
else
  echo "ERROR setup: root privileges or sudo are required to install controller prerequisites." >&2
  exit 2
fi

PACKAGES=(python3 python3-yaml python3-venv openssh-client ca-certificates)
MISSING=()
for package in "${PACKAGES[@]}"; do
  if [[ "$(dpkg-query -W -f='${Status}' "$package" 2>/dev/null || true)" != "install ok installed" ]]; then
    MISSING+=("$package")
  fi
done
if (( ${#MISSING[@]} )); then
  echo "==> Installing missing Solo VPS controller prerequisites"
  "${APT[@]}" update
  "${APT[@]}" install -y --no-install-recommends "${MISSING[@]}"
else
  echo "PASS controller OS prerequisites already installed"
fi

echo "==> Ensuring a controller SSH identity"
python3 scripts/ensure_ssh_key.py

echo "PASS controller OS prerequisites"
