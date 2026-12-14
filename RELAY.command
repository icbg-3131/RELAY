#!/bin/zsh
set -eu
cd "${0:A:h}"
export PATH="/Library/Frameworks/Python.framework/Versions/3.14/bin:/usr/local/bin:$PATH"
exec python3 -m relay "$@"
