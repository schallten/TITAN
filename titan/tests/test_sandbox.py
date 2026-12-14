import main


def test_run_in_sandbox_calls_docker_exec(monkeypatch):
    calls = []

    def fake_run(command, capture_output, text, timeout=None):
        calls.append({"command": command, "timeout": timeout})

        class Result:
            returncode = 0
            stdout = "hello\n"
            stderr = ""

        return Result()

    monkeypatch.setattr(main.subprocess, "run", fake_run)

    output = main.run_in_sandbox("my-container", "echo hello")

    assert calls[0]["command"][:3] == ["docker", "exec", "my-container"]
    assert "echo hello" in calls[0]["command"]
    assert "exit code: 0" in output
    assert "hello" in output


def test_start_sandbox_builds_docker_run(monkeypatch):
    calls = []

    def fake_run(command, capture_output, text, timeout=None):
        calls.append(command)

        class Result:
            returncode = 0
            stdout = "abc123\n"
            stderr = ""

        return Result()

    monkeypatch.setattr(main.subprocess, "run", fake_run)

    name = main.start_sandbox("/workspaces/job-1")

    assert name.startswith("titan-sandbox-")
    command = calls[0]
    assert command[0:2] == ["docker", "run"]
    assert "--network" in command
    assert "none" in command
    assert "--read-only" in command
    assert "titan-sandbox:latest" in command


def test_stop_sandbox_calls_docker_rm(monkeypatch):
    calls = []

    def fake_run(command, capture_output, text, timeout=None):
        calls.append(command)

        class Result:
            returncode = 0
            stdout = ""
            stderr = ""

        return Result()

    monkeypatch.setattr(main.subprocess, "run", fake_run)

    main.stop_sandbox("my-container")

    assert calls[0] == ["docker", "rm", "-f", "my-container"]


def test_execute_tool_uses_sandbox_for_run_command(monkeypatch, tmp_path):
    calls = []

    def fake_run(command, capture_output, text, timeout=None):
        calls.append(command)

        class Result:
            returncode = 0
            stdout = "ok\n"
            stderr = ""

        return Result()

    monkeypatch.setattr(main.subprocess, "run", fake_run)

    output = main.execute_tool(
        "run_command",
        {"command": "echo hi"},
        str(tmp_path),
        container_name="box1",
    )

    assert calls[0][:3] == ["docker", "exec", "box1"]
    assert "ok" in output
