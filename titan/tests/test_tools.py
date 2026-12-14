import main


def test_write_then_read_file(tmp_path):
    workspace = str(tmp_path)

    main.execute_tool(
        "write_file",
        {"path": "hello.txt", "content": "hi"},
        workspace,
    )
    output = main.execute_tool("read_file", {"path": "hello.txt"}, workspace)

    assert output == "hi"


def test_write_file_creates_parent_folders(tmp_path):
    workspace = str(tmp_path)

    main.execute_tool(
        "write_file",
        {"path": "a/b/c.txt", "content": "deep"},
        workspace,
    )
    output = main.execute_tool("read_file", {"path": "a/b/c.txt"}, workspace)

    assert output == "deep"


def test_list_files(tmp_path):
    workspace = str(tmp_path)
    main.execute_tool("write_file", {"path": "one.txt", "content": "1"}, workspace)
    main.execute_tool("write_file", {"path": "two.txt", "content": "2"}, workspace)

    output = main.execute_tool("list_files", {"path": "."}, workspace)

    assert "one.txt" in output
    assert "two.txt" in output


def test_list_files_on_empty_workspace(tmp_path):
    output = main.execute_tool("list_files", {"path": "."}, str(tmp_path))

    assert output == "(empty)"


def test_path_escape_is_rejected(tmp_path):
    workspace = str(tmp_path)

    output = main.execute_tool(
        "write_file",
        {"path": "../evil.txt", "content": "x"},
        workspace,
    )

    assert output.startswith("Error:")
    assert not (tmp_path.parent / "evil.txt").exists()


def test_read_missing_file_returns_error(tmp_path):
    output = main.execute_tool("read_file", {"path": "nope.txt"}, str(tmp_path))

    assert output.startswith("Error:")


def test_run_command(tmp_path):
    output = main.execute_tool(
        "run_command",
        {"command": "echo hello"},
        str(tmp_path),
    )

    assert "exit code: 0" in output
    assert "hello" in output


def test_run_command_in_workspace(tmp_path):
    workspace = str(tmp_path)
    main.execute_tool(
        "write_file",
        {"path": "note.txt", "content": "secret"},
        workspace,
    )

    output = main.execute_tool(
        "run_command",
        {"command": "cat note.txt"},
        workspace,
    )

    assert "secret" in output


def test_unknown_tool_returns_error(tmp_path):
    output = main.execute_tool("does_not_exist", {}, str(tmp_path))

    assert output == "Error: unknown tool does_not_exist"


def test_output_is_truncated(tmp_path, monkeypatch):
    workspace = str(tmp_path)
    (tmp_path / "big.txt").write_text("x" * 100)

    monkeypatch.setattr(main, "TOOL_OUTPUT_MAX_CHARS", 10)
    output = main.execute_tool("read_file", {"path": "big.txt"}, workspace)

    assert len(output) < 100
    assert "[output truncated]" in output
