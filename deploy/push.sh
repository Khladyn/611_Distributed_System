#!/usr/bin/env bash
# Copies code to the 3 CCS Cloud VMs through the SSH gateway.
#   server0 (10.20.201.42) = master  -> gets master code + dataset
#   server1 (10.20.201.43) = worker  -> gets worker code only (NO dataset)
#   server2 (10.20.201.44) = worker  -> gets worker code only (NO dataset)
# Usage (from the project root): bash deploy/push.sh
set -euo pipefail
GW=root@103.231.240.136
DEST=/root/ocr

MASTER_FILES="master.py master_config.txt common/__init__.py common/config.py common/protocol.py dataset"
WORKER_FILES="worker.py worker_config.txt requirements.txt eng.traineddata common deploy/setup_worker.sh"

push() {  # $1 = ssh port, rest = files
  local port=$1; shift
  ssh -p "$port" "$GW" "mkdir -p $DEST/common $DEST/deploy"
  # COPYFILE_DISABLE stops macOS tar from adding "._*" metadata files
  COPYFILE_DISABLE=1 tar --exclude='__pycache__' --exclude='._*' -czf - "$@" \
    | ssh -p "$port" "$GW" "tar -xzf - -C $DEST && find $DEST -name '._*' -delete"
}

push 20298 $MASTER_FILES
push 20299 $WORKER_FILES
push 20300 $WORKER_FILES
echo "Done. Master: ssh -p 20298 $GW ; workers: ports 20299, 20300"
