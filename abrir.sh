#!/bin/bash
# Abre el tablón.
cd "$(dirname "$(readlink -f "$0")")" && exec .venv/bin/python kolmena.py
