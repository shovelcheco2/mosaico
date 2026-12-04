#!/usr/bin/env bash
export GSK_RENDERER="${GSK_RENDERER:-gl}"
exec /usr/bin/python3 "$HOME/.local/share/mosaico/mosaico.py" "$@"
