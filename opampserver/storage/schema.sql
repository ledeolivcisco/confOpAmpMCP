-- Agents known to this server, keyed by their OpAMP instance_uid (hex-encoded bytes).
CREATE TABLE IF NOT EXISTS agents (
    instance_uid TEXT PRIMARY KEY,
    agent_description TEXT,       -- JSON: {identifying_attributes: {...}, non_identifying_attributes: {...}}
    capabilities INTEGER,         -- AgentCapabilities bitmask, as reported by the agent
    last_sequence_num INTEGER,
    health TEXT,                  -- JSON: normalized ComponentHealth tree
    effective_config TEXT,        -- JSON: {filename: {body, content_type}}
    remote_config_status TEXT,    -- JSON: {status, last_remote_config_hash, error_message}
    first_seen_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL
);

-- Per-instance remote config overrides, settable at runtime via the admin API.
-- Falls back to the default/template config (loaded from YAML) when absent.
CREATE TABLE IF NOT EXISTS agent_configs (
    instance_uid TEXT PRIMARY KEY,
    config_map TEXT NOT NULL,     -- JSON: {filename: {body, content_type}}
    updated_at TEXT NOT NULL
);
