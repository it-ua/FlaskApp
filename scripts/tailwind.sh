#!/usr/bin/env bash
# Tailwind CSS standalone CLI (no Node): downloads the pinned version into bin/ and runs it.
# Usage: scripts/tailwind.sh install | build | watch
set -euo pipefail

TAILWIND_VERSION="4.3.5"
DAISYUI_VERSION="5.8.3"

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
bin="$root/bin/tailwindcss"
stamp="$root/bin/.tailwindcss-version"

platform() {
    local os arch
    case "$(uname -s)" in
        Linux) os="linux" ;;
        Darwin) os="macos" ;;
        *) echo "unsupported OS: $(uname -s)" >&2; exit 1 ;;
    esac
    case "$(uname -m)" in
        x86_64 | amd64) arch="x64" ;;
        arm64 | aarch64) arch="arm64" ;;
        *) echo "unsupported architecture: $(uname -m)" >&2; exit 1 ;;
    esac
    echo "$os-$arch"
}

install_tailwind() {
    if [[ -x "$bin" && "$(cat "$stamp" 2>/dev/null)" == "$TAILWIND_VERSION" ]]; then
        return
    fi
    local name url tmp expected actual
    name="tailwindcss-$(platform)"
    url="https://github.com/tailwindlabs/tailwindcss/releases/download/v$TAILWIND_VERSION"
    tmp="$(mktemp -d)"
    mkdir -p "$root/bin"
    curl -fsSL "$url/$name" -o "$tmp/$name"
    curl -fsSL "$url/sha256sums.txt" -o "$tmp/sha256sums.txt"
    expected="$(awk -v n="./$name" '$2 == n {print $1}' "$tmp/sha256sums.txt")"
    actual="$(openssl dgst -sha256 "$tmp/$name" | awk '{print $NF}')"
    if [[ -z "$expected" || "$expected" != "$actual" ]]; then
        rm -rf "$tmp"
        echo "checksum mismatch for $name" >&2
        exit 1
    fi
    install -m 755 "$tmp/$name" "$bin"
    rm -rf "$tmp"
    echo "$TAILWIND_VERSION" > "$stamp"
}

install_daisyui() {
    # daisyui.mjs: components and built-in themes; daisyui-theme.mjs: changes to a theme (our accent color)
    local daisy_stamp="$root/bin/.daisyui-version" name
    if [[ -f "$root/assets/daisyui.mjs" && -f "$root/assets/daisyui-theme.mjs" \
        && "$(cat "$daisy_stamp" 2>/dev/null)" == "$DAISYUI_VERSION" ]]; then
        return
    fi
    mkdir -p "$root/bin"
    for name in daisyui.mjs daisyui-theme.mjs; do
        curl -fsSL "https://github.com/saadeghi/daisyui/releases/download/v$DAISYUI_VERSION/$name" -o "$root/assets/$name"
    done
    echo "$DAISYUI_VERSION" > "$daisy_stamp"
}

run() {
    install_tailwind
    install_daisyui
    "$bin" -i "$root/assets/app.css" -o "$root/app/static/css/app.css" "$@"
}

case "${1:-}" in
    install) install_tailwind; install_daisyui ;;
    build) run --minify ;;
    watch) run --watch ;;
    *) echo "usage: $0 install|build|watch" >&2; exit 2 ;;
esac
