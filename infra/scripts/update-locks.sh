#!/usr/bin/env bash
# Create or refresh the provider lock file (.terraform.lock.hcl) of every Terraform stack.
#
# Run it on your own computer (it needs the internet and Terraform 1.11 or newer), then commit the
# three files it writes. CI and the deploy workflow run `terraform init -lockfile=readonly`, which
# fails instead of silently using a provider version nobody reviewed.
#
# The lock holds checksums for the platforms in the list below: the GitHub runners (linux_amd64)
# and common developer machines. Add a platform here if your team uses another.
set -euo pipefail
cd "$(dirname "$0")/../.."

for dir in infra/bootstrap infra/environments/dev infra/environments/prod; do
  echo "== $dir"
  terraform -chdir="$dir" init -backend=false -input=false -upgrade >/dev/null
  terraform -chdir="$dir" providers lock \
    -platform=linux_amd64 -platform=linux_arm64 \
    -platform=darwin_amd64 -platform=darwin_arm64 \
    -platform=windows_amd64
done

echo
echo "Now commit: infra/*/.terraform.lock.hcl infra/environments/*/.terraform.lock.hcl"
