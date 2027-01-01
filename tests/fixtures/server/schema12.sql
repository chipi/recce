-- A server's database of schema 12, made by the code of cab13c81: one task leased, one
-- queued. For tests/server/test_job_node.py.
BEGIN TRANSACTION;
CREATE TABLE agents (
    agent_id TEXT PRIMARY KEY, name TEXT, backends TEXT, memory_gb REAL, stages TEXT,
    registered_at REAL
, last_seen REAL, token_sha256 TEXT, machine TEXT, versions TEXT, holds TEXT, resting TEXT, last_resort INTEGER DEFAULT 0);
INSERT INTO "agents" VALUES('agt-b38506837ad4','x3','["cpu"]',NULL,'["sfm/colmap", "mesh/openmvs", "datasheet/full"]',1000.0,1000.0,'844b69c4d54cc264bc2dadb6bb70f53bc123beafc0f58d81ed8cd4a07c24a5a7','{"host": "x3-host"}','{"sfm/colmap": "27", "mesh/openmvs": "8", "datasheet/full": "29"}',NULL,NULL,0);
CREATE TABLE attempts (
    task_id TEXT, attempt INTEGER, node TEXT, started_at REAL, ended_at REAL, ending TEXT
, machine TEXT, because TEXT, detail TEXT);
INSERT INTO "attempts" VALUES('tsk-a235b3ebe050',1,'x3',1000.0,NULL,NULL,'x3-host','only node that can run it',NULL);
CREATE TABLE blob_grants (
    member_id TEXT, sha256 TEXT, bytes INTEGER, PRIMARY KEY (member_id, sha256)
);
CREATE TABLE deletions (
    at REAL, by_member TEXT, of_member TEXT, what TEXT, count INTEGER, bytes INTEGER
);
CREATE TABLE invitations (
    code_sha256 TEXT PRIMARY KEY, name TEXT, created_at REAL, expires_at REAL, used_at REAL,
    member_id TEXT
);
CREATE TABLE jobs (
    job_id TEXT PRIMARY KEY, kind TEXT, recipe TEXT, spec TEXT, state TEXT,
    outputs TEXT, error TEXT, created_at REAL
, inventory TEXT, member_id TEXT, warnings TEXT);
INSERT INTO "jobs" VALUES('job-f00f87727549','full_pass','e2e-1','{"kind": "full_pass", "recipe": "e2e-1", "products": ["mesh_dense"], "counts": {"photos": 20, "depth_maps": 0}, "long_side": 1920, "params": {}}','running','{"_datasheet": {"inputs": {}, "params": {"job_id": "job-f00f87727549", "counts": {"photos": 20, "depth_maps": 0}, "fusion": null}}}',NULL,1000.0,NULL,'owner',NULL);
INSERT INTO "jobs" VALUES('job-1d603c3c8b25','full_pass','e2e-1','{"kind": "full_pass", "recipe": "e2e-1", "products": ["mesh_dense"], "counts": {"photos": 20, "depth_maps": 0}, "long_side": 1920, "params": {}}','queued','{"_datasheet": {"inputs": {}, "params": {"job_id": "job-1d603c3c8b25", "counts": {"photos": 20, "depth_maps": 0}, "fusion": null}}}',NULL,1000.0,NULL,'owner',NULL);
CREATE TABLE members (
    member_id TEXT PRIMARY KEY, name TEXT, role TEXT, created_at REAL, last_used REAL,
    removed_at REAL, allows_owner_access INTEGER DEFAULT 0,
    removed_jobs INTEGER, removed_shares INTEGER, removed_blobs INTEGER, removed_bytes INTEGER
, weight REAL DEFAULT 1, max_running_jobs INTEGER, max_stored_gb REAL, max_open_jobs INTEGER, stored_bytes INTEGER DEFAULT 0);
INSERT INTO "members" VALUES('owner','owner','owner',1000.0,NULL,NULL,0,NULL,NULL,NULL,NULL,1.0,NULL,NULL,NULL,0);
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT);
INSERT INTO "meta" VALUES('schema','12');
CREATE TABLE node_commands (
    command_id TEXT PRIMARY KEY, token_sha256 TEXT, kind TEXT, params TEXT, created_at REAL,
    finished_at REAL, ok INTEGER, freed_bytes INTEGER, reason TEXT
);
CREATE TABLE node_uploads (
    task_id TEXT, sha256 TEXT, PRIMARY KEY (task_id, sha256)
);
CREATE TABLE shares (share_id TEXT PRIMARY KEY, member_id TEXT, bytes INTEGER);
CREATE TABLE tasks (
    task_id TEXT PRIMARY KEY, job_id TEXT, seq INTEGER, stage TEXT, inputs TEXT, params TEXT,
    state TEXT, agent_id TEXT, lease_expires REAL, attempts INTEGER DEFAULT 0,
    outputs TEXT, error TEXT, created_at REAL, cache_key TEXT
, holders TEXT, produced_by TEXT, sizes TEXT, member_id TEXT, need_gb REAL, targets TEXT, photos INTEGER, long_side INTEGER, extra INTEGER DEFAULT 0, held_since REAL, held_for TEXT, note TEXT, stranded_since REAL, on_battery INTEGER DEFAULT 0);
INSERT INTO "tasks" VALUES('tsk-a235b3ebe050','job-f00f87727549',0,'sfm/colmap','{"image/0": "cc5ebc646150889d82afa36a0f8ebcf0c3a037a81fa2a7f21df23cd6e801ed8f"}','{"poses": "prior", "guided": "required"}','leased','agt-b38506837ad4',1060.0,1,NULL,NULL,1000.0,'da0cdf673419b6cfb8d5054e4eeb6812297a58fc81a80f515b2a616a871213ba','["agt-b38506837ad4"]',NULL,NULL,'owner',8.94,NULL,20,1920,0,NULL,NULL,NULL,NULL,0);
INSERT INTO "tasks" VALUES('tsk-96ce46f043b7','job-1d603c3c8b25',0,'sfm/colmap','{"image/0": "e7825afd4dba4f8fa840c305377165b2e3cc73d900219eda610ddcd93abf05cc"}','{"poses": "prior", "guided": "required"}','queued',NULL,NULL,0,NULL,NULL,1000.0,'63d0557972e0feeb66f68fd26005f2617f3cb214dab2ad4dc47f93f2d27f2ac5',NULL,NULL,NULL,'owner',8.94,NULL,20,1920,0,NULL,NULL,NULL,NULL,0);
CREATE TABLE tokens (
    token_sha256 TEXT PRIMARY KEY, client_name TEXT, created_at REAL
, paused INTEGER DEFAULT 0, role TEXT, member_id TEXT, login_id TEXT, last_used REAL);
INSERT INTO "tokens" VALUES('844b69c4d54cc264bc2dadb6bb70f53bc123beafc0f58d81ed8cd4a07c24a5a7','x3',1000.0,0,'node',NULL,'9d7d8f2533e623f2',NULL);
CREATE TABLE usage (
    attempt_id INTEGER, member_id TEXT, job_id TEXT, task_id TEXT, stage TEXT, node TEXT,
    started_at REAL, ended_at REAL, wall_s REAL, outcome TEXT, input_bytes INTEGER,
    output_bytes INTEGER, peak_bytes INTEGER, attempts INTEGER, jobs INTEGER
, machine TEXT, photos INTEGER, long_side INTEGER);
CREATE INDEX blob_grants_sha ON blob_grants (sha256);
CREATE INDEX node_uploads_sha ON node_uploads (sha256);
CREATE INDEX usage_attempt ON usage (attempt_id);
CREATE INDEX usage_ended ON usage (ended_at);
CREATE INDEX node_commands_node ON node_commands (token_sha256);
CREATE INDEX tasks_queue ON tasks (state, created_at, seq, agent_id,
    task_id, job_id, stage, member_id, need_gb, targets, photos, long_side, extra);
CREATE INDEX tasks_job ON tasks (job_id);
CREATE INDEX tasks_cache ON tasks (cache_key, member_id);
CREATE INDEX jobs_state ON jobs (job_id, state);
CREATE INDEX attempts_task ON attempts (task_id);
CREATE INDEX agents_token ON agents (token_sha256, registered_at);
COMMIT;
