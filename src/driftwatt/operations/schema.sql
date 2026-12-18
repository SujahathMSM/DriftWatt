CREATE TABLE IF NOT EXISTS dw_forecasts (
    target date PRIMARY KEY,
    cutoff timestamptz NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    model_version text NOT NULL,
    payload jsonb NOT NULL,
    score jsonb,
    CHECK (jsonb_array_length(payload) IN (46,48,50))
);

CREATE TABLE IF NOT EXISTS dw_events (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    occurred timestamptz NOT NULL DEFAULT now(),
    job text NOT NULL,
    day date NOT NULL,
    ok boolean NOT NULL,
    details jsonb NOT NULL
);
CREATE INDEX IF NOT EXISTS dw_events_latest ON dw_events (job, id DESC);

CREATE TABLE IF NOT EXISTS dw_releases (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    active text NOT NULL,
    prior text NOT NULL,
    action text NOT NULL,
    metadata jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);
