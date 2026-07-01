#!/bin/bash
source /root/discovery_amo/venv/bin/activate
pkill -f "python /root/discovery_amo/main.py" 2>/dev/null || true
python /root/discovery_amo/main.py