ALTER TABLE agg SET (
  timescaledb.compress,
  timescaledb.compress_segmentby = 'entity_id,signal,window_type',
  timescaledb.compress_orderby = 'ts DESC'
);

SELECT add_compression_policy('agg', INTERVAL '2 hours', if_not_exists => TRUE);
