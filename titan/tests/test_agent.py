import main


def test_run_agent_writes_file_and_finishes(tmp_path, monkeypatch):
    calls = []

    def fake_call_llm(messages):
        calls.append(len(messages))
        if len(calls) == 1:
            return {
                "content": None,
                "tool_calls": [
                    {
                        "id": "call_1",
                        "function": {
                            "name": "write_file",
                            "arguments": '{"path": "hello.py", "content": "print(1)"}',
                        },
                    }
                ],
            }
        return {"content": "Done: created hello.py", "tool_calls": None}

    monkeypatch.setattr(main, "call_llm", fake_call_llm)

    outcome = main.run_agent("create hello.py", str(tmp_path))

    assert outcome["result"] == "Done: created hello.py"
    assert outcome["iterations"] == 2
    assert (tmp_path / "hello.py").read_text() == "print(1)"
    assert len(calls) == 2


def test_run_agent_stops_at_max_iterations(tmp_path, monkeypatch):
    def fake_call_llm(messages):
        return {
            "content": None,
            "tool_calls": [
                {
                    "id": "call_" + str(len(messages)),
                    "function": {"name": "list_files", "arguments": "{}"},
                }
            ],
        }

    monkeypatch.setattr(main, "call_llm", fake_call_llm)

    outcome = main.run_agent("never ends", str(tmp_path))

    assert outcome["iterations"] == main.AGENT_MAX_ITERATIONS
    assert (
        outcome["result"]
        == "Agent reached the maximum number of iterations"
    )


def test_run_agent_timeout(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "AGENT_MAX_SECONDS", -1)

    outcome = main.run_agent("any task", str(tmp_path))

    assert outcome["result"] == "Agent timed out"
    assert outcome["iterations"] == 0


def test_agent_run_endpoint(client, monkeypatch, tmp_path):
    def fake_call_llm(messages):
        return {"content": "All done", "tool_calls": None}

    monkeypatch.setattr(main, "call_llm", fake_call_llm)
    monkeypatch.setattr(main, "WORKSPACE_ROOT", str(tmp_path))
    monkeypatch.setattr(main, "start_sandbox", lambda workspace: "test-container")
    monkeypatch.setattr(main, "stop_sandbox", lambda container_name: None)

    response = client.post("/agent/run", json={"task": "say hi"})

    assert response.status_code == 200
    data = response.json()
    assert data["result"] == "All done"
    assert data["iterations"] == 1
    assert data["workspace"] != ""


def test_agent_run_endpoint_requires_task(client):
    response = client.post("/agent/run", json={"task": "  "})

    assert response.status_code == 400
    assert response.json()["detail"] == "Task is required"
