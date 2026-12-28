"""A task that only lapses failed is still its holders': a node that was out of reach may yet hand
in the result."""

from __future__ import annotations

# How a failure by lapses reads, and how its last attempt ended.
LAPSE_ERROR = "lease lapsed"
LAPSED = "stopped answering"

# How long after that last attempt a result is still taken is the server's setting
# (`Housekeeping.late_result_h`).
# Over `tasks t`, with one parameter: the earliest end of a last attempt that still counts. A
# dense product the job went on without is wanted only until the datasheet is begun; a fusion or
# a texture it went on without is not taken back, as the stages after it have begun without it.
OPEN_TO_LATE_RESULT = f"""(t.state='failed' AND t.error LIKE '{LAPSE_ERROR} %'
    AND EXISTS (SELECT 1 FROM jobs j WHERE j.job_id = t.job_id
        AND ((j.state='failed' AND j.error = t.stage || ': ' || t.error)
            OR (t.stage IN ('sfm/colmap', 'mesh/openmvs', 'splat/brush') AND j.state='running'
            AND NOT EXISTS (SELECT 1 FROM tasks d WHERE d.job_id = t.job_id
                AND d.stage='datasheet/full' AND (d.state!='queued' OR d.attempts>0)))))
    AND (SELECT a.ending='{LAPSED}' AND a.ended_at>=? FROM attempts a
        WHERE a.task_id = t.task_id ORDER BY a.rowid DESC LIMIT 1))"""  # noqa: S608 -- constants only
# Likewise: the tasks a node may still send files for.
STILL_HELD = f"(t.state IN ('leased', 'queued') OR {OPEN_TO_LATE_RESULT})"
