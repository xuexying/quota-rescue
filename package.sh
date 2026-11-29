#!/usr/bin/env bash
# Build quota-rescue.zip for uploading in Claude (Customize > Skills > Upload a skill).
# The zip has the skill folder at its root, as the upload requires.
set -euo pipefail
cd "$(dirname "$0")"
rm -f quota-rescue.zip
zip -r quota-rescue.zip quota-rescue -x '*.DS_Store' -x '*/__pycache__/*' -x '*.pyc'
echo "built: $(pwd)/quota-rescue.zip"
