from click.testing import CliRunner

from dogi.cli import _resolve_runtime_hint, _rules_runtime_hint, _scan_project_state, cli


def test_scan_default_does_not_call_ollama(tmp_path, monkeypatch):
    (tmp_path / "pyproject.toml").write_text("[project]\nname = 'x'\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    ollama_called = {"value": False}

    def fake_ollama(project_dir, state):
        ollama_called["value"] = True
        return {"image": "alpine", "command": "sleep", "service": "app"}

    monkeypatch.setattr("dogi.cli._ollama_runtime_hint", fake_ollama)
    result = CliRunner().invoke(cli, ["scan"])
    assert result.exit_code == 0
    assert ollama_called["value"] is False
    assert "규칙 기반" in result.output
    assert (tmp_path / "DOGI_COMMANDS.txt").exists()
    assert (tmp_path / ".dogi_scan.json").exists()


def test_scan_use_llm_calls_ollama(tmp_path, monkeypatch):
    (tmp_path / "package.json").write_text("{}", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    ollama_called = {"value": False}

    def fake_ollama(project_dir, state):
        ollama_called["value"] = True
        return {
            "image": "node:20-alpine",
            "command": "npm run dev",
            "service": "web",
        }

    monkeypatch.setattr("dogi.cli._ollama_runtime_hint", fake_ollama)
    result = CliRunner().invoke(cli, ["scan", "--use-llm"])
    assert result.exit_code == 0
    assert ollama_called["value"] is True
    assert "Ollama" in result.output


def test_rules_runtime_hint_pyproject():
    hint = _rules_runtime_hint(
        {
            "has_pyproject_toml": True,
            "has_package_json": False,
            "has_requirements_txt": False,
        }
    )
    assert hint["image"] == "python:3.11-slim"
    assert hint["service"] == "app"


def test_resolve_runtime_hint_without_llm():
    state = {"has_package_json": True}
    hint, source = _resolve_runtime_hint(
        __import__("pathlib").Path("."),
        state,
        use_llm=False,
    )
    assert source == "rules"
    assert hint["image"] == "node:20-alpine"
