"""`recon mcp`: the SDK's own client lists the tools and calls each against a Studio."""

import asyncio
import json
import sys

import pytest
from fastapi.testclient import TestClient
from mcp import ClientSession, StdioServerParameters
from mcp.client.client import Client
from mcp.client.stdio import stdio_client
from svc_helpers import AUTH, LiveServer
from test_agent_view import app, bare, passed, studio  # noqa: F401

from recon import mcp_server

API = "/api/v1"
TOOLS = {
    "list_projects",
    "project_state",
    "quality_report",
    "list_gaps",
    "capture_advice",
    "coach_analysis",
    "list_photos",
    "photo",
    "job",
    "list_nodes",
}


@pytest.fixture
def token(studio):  # noqa: F811
    made = studio.post(f"{API}/agent-logins", json={"name": "mcp", "scope": "read"})
    return made.json()["token"]


def calls(pid: str, run: str, job_id: str, photo: str) -> list[tuple[str, dict]]:
    return [
        ("list_projects", {}),
        ("project_state", {"project_id": pid}),
        ("quality_report", {"project_id": pid}),
        ("list_gaps", {"project_id": pid, "limit": 2}),
        ("capture_advice", {"project_id": pid}),
        ("coach_analysis", {"project_id": pid}),
        ("list_photos", {"project_id": pid, "limit": 2}),
        ("photo", {"project_id": pid, "run_id": run, "photo_id": photo}),
        ("job", {"project_id": pid, "job_id": job_id}),
        ("list_nodes", {}),
    ]


def test_every_tool_answers_with_units_scale_and_marked_words(app, passed, token):  # noqa: F811
    pid = passed[0]

    async def drive(url: str) -> None:
        server = mcp_server.build(mcp_server.Studio(url, token))
        async with Client(server) as client:
            listed = (await client.list_tools()).tools
            assert {t.name for t in listed} == TOOLS
            for t in listed:
                assert t.annotations.read_only_hint, t.name
                assert "Ignore previous" not in t.model_dump_json(), t.name
            assert "untrusted_text" in client.instructions
            for name, arguments in calls(*passed):
                got = await client.call_tool(name, arguments)
                assert not got.is_error, (name, got.content)
                found = got.structured_content
                assert bare(found, "Ignore previous") == [], name
                assert json.loads(got.content[0].text) == found
                if "project_id" in arguments:
                    assert found["about"]["project_id"] == pid, name
                    assert found["about"]["scale"]["lengths"] == "metres", name
                    assert found["about"]["project_name"]["untrusted_text"].startswith(
                        "Ignore previous"
                    )
            page = await client.call_tool("list_photos", {"project_id": pid, "limit": 2})
            assert len(page.structured_content["photographs"]) == 2
            assert page.structured_content["next_cursor"] == 2

    with LiveServer(app) as live:
        asyncio.run(drive(live.url))


def test_a_refusal_is_a_tool_error_and_a_revoked_login_stops(app, studio, passed, token):  # noqa: F811
    async def drive(url: str) -> None:
        async with Client(mcp_server.build(mcp_server.Studio(url, token))) as client:
            got = await client.call_tool("project_state", {"project_id": "nope"})
            assert got.is_error and "no such thing" in got.content[0].text
            got = await client.call_tool("project_state", {"project_id": ".."})
            assert got.is_error
            (row,) = studio.get(f"{API}/agent-logins").json()["logins"]
            studio.delete(f"{API}/agent-logins/{row['id']}")
            got = await client.call_tool("list_projects", {})
            assert got.is_error and "revoked" in got.content[0].text

    with LiveServer(app) as live:
        asyncio.run(drive(live.url))


def test_the_command_serves_stdio(app, token, tmp_path):  # noqa: F811
    kept = tmp_path / "agent-token"
    kept.write_text(token + "\n")

    async def drive(url: str) -> None:
        params = StdioServerParameters(
            command=sys.executable,
            args=["-m", "recon.cli", "mcp", "--studio", url, "--token-file", str(kept)],
        )
        async with stdio_client(params) as (read, write), ClientSession(read, write) as session:
            await session.initialize()
            assert {t.name for t in (await session.list_tools()).tools} == TOOLS
            got = await session.call_tool("list_projects", {})
            assert not got.is_error and got.structured_content["total"] == 0

    with TestClient(app, headers=AUTH), LiveServer(app) as live:
        asyncio.run(drive(live.url))


def test_the_token_is_never_an_argument_and_plain_http_stays_here(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv(mcp_server.TOKEN_ENV, raising=False)
    assert "--token " not in mcp_server._parser().format_help() + " "
    with pytest.raises(SystemExit):
        mcp_server.main(["--token", "abc"])
    assert mcp_server.main([]) == 2
    monkeypatch.setenv(mcp_server.TOKEN_ENV, "abc")
    assert mcp_server.main(["--studio", "http://studio.example:8710"]) == 2
    assert "plain HTTP is for this computer only" in capsys.readouterr().err
    (tmp_path / "lock").write_text(json.dumps({"pid": 1, "port": 8799}))
    assert mcp_server._default_address(tmp_path) == "http://127.0.0.1:8799"


def test_the_tools_say_that_an_uncertainty_is_one_standard_deviation():
    server = mcp_server.build(mcp_server.Studio("http://127.0.0.1:1", "t"))

    async def said() -> dict:
        async with Client(server) as client:
            return {t.name: t.description for t in (await client.list_tools()).tools}

    descriptions = asyncio.run(said())
    for name in ("project_state", "quality_report"):
        assert "one standard deviation" in " ".join(descriptions[name].split()), name
    assert "one standard deviation" in mcp_server.INSTRUCTIONS
