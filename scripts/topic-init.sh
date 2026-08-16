#!/bin/sh
set -eu
BROKERS="${RPK_BROKERS:-redpanda:9092}"
rpk() { command rpk -X "brokers=${BROKERS}" "$@"; }

create() {
  name="$1"
  parts="$2"
  shift 2
  if rpk topic list 2>/dev/null | awk 'NR>1 {print $1}' | grep -qx "$name"; then
    echo "skip $name (exists, partitions=$parts)"
    return 0
  fi
  rpk topic create "$name" -p "$parts" -r 1 "$@"
}

create iot.ingress 24
create iot.raw 24
create iot.agg.1m 12
create iot.agg.5m 12
create iot.anomaly 12
create iot.decision 6
create iot.late 6
create iot.dlq 6
create iot.retry.5s 6
create iot.retry.1m 6
create iot.retry.10m 6
create iot.entity.state 12 -c cleanup.policy=compact
create iot.action.ack 6
create agent.diagnose 6
create agent.plan 6
create agent.verify 6
create agent.revise 6
create agent.trace 6
create agent.dq 3
create agent.report 3

echo "---- topics ----"
rpk topic list
echo "topic-init OK"
