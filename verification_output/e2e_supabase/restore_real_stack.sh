#!/usr/bin/env bash
set -e
cd /mnt/c/Project/StockerPro/StockerPro/backend
PY=/home/rajesh/venv_stockerpro/bin/python
nohup "$PY" -m uvicorn main:app --host 0.0.0.0 --port 8001 --reload --log-level info \
  > /tmp/stockerpro-uvicorn-restore.log 2>&1 &
echo $! > /tmp/stockerpro-uvicorn-restore.pid
nohup "$PY" scheduler_worker.py \
  > /tmp/stockerpro-scheduler-restore.log 2>&1 &
echo $! > /tmp/stockerpro-scheduler-restore.pid
printf 'RESTORE_LAUNCHED\n'
