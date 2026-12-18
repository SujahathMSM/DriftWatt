CREATE TABLE IF NOT EXISTS driftwatt_snapshot (
    digest text PRIMARY KEY CHECK (length(digest) = 64),
    target date NOT NULL,
    mode text NOT NULL CHECK (mode IN ('actual','inputs','all')),
    raw_payload jsonb NOT NULL
);

CREATE TABLE IF NOT EXISTS driftwatt_reading (
    digest text NOT NULL REFERENCES driftwatt_snapshot,
    series text NOT NULL,
    valid_time timestamptz NOT NULL,
    value double precision NOT NULL,
    available_at timestamptz NOT NULL,
    ingested_at timestamptz NOT NULL,
    period smallint,
    nominal_at timestamptz,
    PRIMARY KEY (digest, series, valid_time),
    CHECK (period BETWEEN 1 AND 50),
    CHECK (available_at <= ingested_at),
    CHECK ((series IN ('INDO', 'NDF')) = (period IS NOT NULL))
);

CREATE INDEX IF NOT EXISTS driftwatt_series_time
    ON driftwatt_reading (series, valid_time, available_at);
