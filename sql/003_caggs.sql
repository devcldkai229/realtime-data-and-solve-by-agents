CREATE MATERIALIZED VIEW IF NOT EXISTS agg_1h
WITH (timescaledb.continuous) AS
SELECT
  time_bucket('1 hour', ts) AS bucket,
  entity_id,
  signal,
  sum(n) AS n,
  sum(mean_v * n) / NULLIF(sum(n), 0) AS mean_v,
  min(min_v) AS min_v,
  max(max_v) AS max_v
FROM agg
GROUP BY bucket, entity_id, signal
WITH NO DATA;

SELECT add_continuous_aggregate_policy(
  'agg_1h',
  start_offset => INTERVAL '3 hours',
  end_offset => INTERVAL '1 minute',
  schedule_interval => INTERVAL '1 minute',
  if_not_exists => TRUE
);
