#!/bin/bash
# Linux x86_64 GitHub runners. Verify each archive before extracting any executable.
set -euo pipefail
tools="${RUNNER_TEMP:?}/dpm-tools"
mkdir -p "$tools"
fetch() {
    local tool=$1 url=$2 hash=$3
    curl -fsSL --retry 3 "$url" -o "$tools/$tool.tar.gz"
    printf '%s  %s\n' "$hash" "$tools/$tool.tar.gz" | sha256sum --check
    tar -xzf "$tools/$tool.tar.gz" -C "$tools" "$tool"
}
fetch gitleaks https://github.com/gitleaks/gitleaks/releases/download/v8.30.1/gitleaks_8.30.1_linux_x64.tar.gz \
    551f6fc83ea457d62a0d98237cbad105af8d557003051f41f3e7ca7b3f2470eb
fetch trivy https://github.com/aquasecurity/trivy/releases/download/v0.77.0/trivy_0.77.0_Linux-64bit.tar.gz \
    c9504e6ff8184b91e8e7266c84ad8538f76347f1e5488e07cb083855883cd9a6
echo "$tools" >> "$GITHUB_PATH"
"$tools/gitleaks" git --redact=100 --no-banner .
"$tools/trivy" fs --scanners vuln --severity CRITICAL --ignore-unfixed --exit-code 1 panel
