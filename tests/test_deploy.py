from pathlib import Path

from click.testing import CliRunner

from dogi.cli import GitPullCheckResult, cli


def _write_compose(root: Path) -> None:
    (root / "docker-compose.yml").write_text(
        "services:\n"
        "  app:\n"
        "    image: python:3.11-slim\n"
        "    command: [\"sh\", \"-lc\", \"sleep infinity\"]\n",
        encoding="utf-8",
    )


def _run_collector(calls: list[list[str]], rc: int = 0):
    def fake_run_process(cwd, argv, **kwargs):
        calls.append(argv)
        return rc

    return fake_run_process


def _mock_git_pull_ok(monkeypatch, remote_url: str = "https://github.com/user/repo.git"):
    monkeypatch.setattr(
        "dogi.cli._check_git_pull_ready",
        lambda cwd, branch: GitPullCheckResult(ok=True, remote_url=remote_url),
    )


def test_deploy_success_path(tmp_path, monkeypatch):
    _write_compose(tmp_path)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("dogi.cli._is_git_repo", lambda _: True)
    _mock_git_pull_ok(monkeypatch)

    calls = []
    monkeypatch.setattr("dogi.cli._run_process", _run_collector(calls, rc=0))

    result = CliRunner().invoke(cli, ["deploy"])
    assert result.exit_code == 0
    assert calls == [
        ["git", "pull", "origin", "main"],
        ["docker", "compose", "build"],
        ["docker", "compose", "up", "-d"],
        ["docker", "compose", "ps"],
        ["docker", "compose", "logs", "--tail=50", "app"],
    ]
    assert (tmp_path / "logs").exists()


def test_deploy_fails_without_compose(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    result = CliRunner().invoke(cli, ["deploy"])
    assert result.exit_code == 1
    assert "docker-compose.yml" in result.output


def test_deploy_skip_options(tmp_path, monkeypatch):
    _write_compose(tmp_path)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("dogi.cli._is_git_repo", lambda _: False)

    calls = []
    monkeypatch.setattr("dogi.cli._run_process", _run_collector(calls, rc=0))

    result = CliRunner().invoke(
        cli,
        ["deploy", "--skip-git-pull", "--skip-build", "--skip-healthcheck"],
    )
    assert result.exit_code == 0
    assert calls == [["docker", "compose", "up", "-d"]]


def test_deploy_dry_run(tmp_path, monkeypatch):
    _write_compose(tmp_path)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("dogi.cli._is_git_repo", lambda _: True)
    _mock_git_pull_ok(monkeypatch)

    calls = []
    monkeypatch.setattr("dogi.cli._run_process", _run_collector(calls, rc=0))

    result = CliRunner().invoke(cli, ["deploy", "--dry-run"])
    assert result.exit_code == 0
    assert "git pull origin main" in result.output
    assert "deploy plan (DRY-RUN)" in result.output
    assert calls == []


def test_deploy_invalid_branch_name_fails(tmp_path, monkeypatch):
    _write_compose(tmp_path)
    monkeypatch.chdir(tmp_path)
    result = CliRunner().invoke(cli, ["deploy", "--branch", "bad branch"])
    assert result.exit_code == 1
    assert "유효하지 않은 브랜치명" in result.output


def test_deploy_service_not_exists_fails(tmp_path, monkeypatch):
    _write_compose(tmp_path)
    monkeypatch.chdir(tmp_path)
    result = CliRunner().invoke(cli, ["deploy", "--service", "web", "--skip-git-pull"])
    assert result.exit_code == 1
    assert "compose 파일에 없습니다" in result.output


def test_deploy_git_required_when_not_skipped(tmp_path, monkeypatch):
    _write_compose(tmp_path)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("dogi.cli._is_git_repo", lambda _: False)
    monkeypatch.setattr(
        "dogi.cli._check_git_pull_ready",
        lambda cwd, branch: GitPullCheckResult(
            ok=False,
            error_code="not_repo",
            message="git pull 단계 실행 불가: 현재 경로가 Git 저장소가 아닙니다.",
        ),
    )
    result = CliRunner().invoke(cli, ["deploy"])
    assert result.exit_code == 1
    assert "Git 저장소" in result.output


def test_deploy_git_not_required_when_skipped(tmp_path, monkeypatch):
    _write_compose(tmp_path)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("dogi.cli._is_git_repo", lambda _: False)
    calls = []
    monkeypatch.setattr("dogi.cli._run_process", _run_collector(calls, rc=0))
    result = CliRunner().invoke(cli, ["deploy", "--skip-git-pull"])
    assert result.exit_code == 0
    assert calls[0] == ["docker", "compose", "build"]


def test_deploy_build_failure_stops_following_steps(tmp_path, monkeypatch):
    _write_compose(tmp_path)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("dogi.cli._is_git_repo", lambda _: True)
    _mock_git_pull_ok(monkeypatch)
    calls = []

    def fake_run(cwd, argv, **kwargs):
        calls.append(argv)
        if argv == ["docker", "compose", "build"]:
            return 1
        return 0

    monkeypatch.setattr("dogi.cli._run_process", fake_run)
    result = CliRunner().invoke(cli, ["deploy"])
    assert result.exit_code == 1
    assert ["docker", "compose", "up", "-d"] not in calls


def test_deploy_up_failure_stops_healthcheck(tmp_path, monkeypatch):
    _write_compose(tmp_path)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("dogi.cli._is_git_repo", lambda _: True)
    _mock_git_pull_ok(monkeypatch)
    calls = []

    def fake_run(cwd, argv, **kwargs):
        calls.append(argv)
        if argv == ["docker", "compose", "up", "-d"]:
            return 2
        return 0

    monkeypatch.setattr("dogi.cli._run_process", fake_run)
    result = CliRunner().invoke(cli, ["deploy"])
    assert result.exit_code == 1
    assert ["docker", "compose", "ps"] not in calls


def test_deploy_healthcheck_failure_fails(tmp_path, monkeypatch):
    _write_compose(tmp_path)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("dogi.cli._is_git_repo", lambda _: True)
    _mock_git_pull_ok(monkeypatch)
    calls = []

    def fake_run(cwd, argv, **kwargs):
        calls.append(argv)
        if argv == ["docker", "compose", "ps"]:
            return 3
        return 0

    monkeypatch.setattr("dogi.cli._run_process", fake_run)
    result = CliRunner().invoke(cli, ["deploy"])
    assert result.exit_code == 1


def test_deploy_skip_healthcheck_omits_health_steps(tmp_path, monkeypatch):
    _write_compose(tmp_path)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("dogi.cli._is_git_repo", lambda _: True)
    _mock_git_pull_ok(monkeypatch)
    calls = []
    monkeypatch.setattr("dogi.cli._run_process", _run_collector(calls, rc=0))
    result = CliRunner().invoke(cli, ["deploy", "--skip-healthcheck"])
    assert result.exit_code == 0
    assert ["docker", "compose", "ps"] not in calls
    assert ["docker", "compose", "logs", "--tail=50", "app"] not in calls


def test_deploy_log_file_option_writes_custom_path(tmp_path, monkeypatch):
    _write_compose(tmp_path)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("dogi.cli._is_git_repo", lambda _: True)
    _mock_git_pull_ok(monkeypatch)
    calls = []
    monkeypatch.setattr("dogi.cli._run_process", _run_collector(calls, rc=0))
    result = CliRunner().invoke(cli, ["deploy", "--log-file", "artifacts/deploy.log"])
    assert result.exit_code == 0
    assert (tmp_path / "artifacts" / "deploy.log").exists()


def test_deploy_log_file_absolute_path(tmp_path, monkeypatch):
    _write_compose(tmp_path)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("dogi.cli._is_git_repo", lambda _: True)
    _mock_git_pull_ok(monkeypatch)
    monkeypatch.setattr("dogi.cli._run_process", _run_collector([], rc=0))
    abs_log = tmp_path / "x" / "custom.log"
    result = CliRunner().invoke(cli, ["deploy", "--log-file", str(abs_log)])
    assert result.exit_code == 0
    assert abs_log.exists()


def test_deploy_compose_yml_is_supported(tmp_path, monkeypatch):
    (tmp_path / "compose.yml").write_text(
        "services:\n  app:\n    image: alpine\n",
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("dogi.cli._is_git_repo", lambda _: True)
    _mock_git_pull_ok(monkeypatch)
    calls = []
    monkeypatch.setattr("dogi.cli._run_process", _run_collector(calls, rc=0))
    result = CliRunner().invoke(cli, ["deploy"])
    assert result.exit_code == 0


def test_deploy_service_name_is_sanitized(tmp_path, monkeypatch):
    _write_compose(tmp_path)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("dogi.cli._is_git_repo", lambda _: True)
    _mock_git_pull_ok(monkeypatch)
    calls = []
    monkeypatch.setattr("dogi.cli._run_process", _run_collector(calls, rc=0))
    result = CliRunner().invoke(cli, ["deploy", "--service", "APP!!"])
    assert result.exit_code == 0
    assert ["docker", "compose", "logs", "--tail=50", "app"] in calls


def test_deploy_auto_service_when_app_missing(tmp_path, monkeypatch):
    (tmp_path / "docker-compose.yml").write_text(
        "services:\n  web:\n    image: nginx:alpine\n",
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("dogi.cli._is_git_repo", lambda _: True)
    calls = []
    monkeypatch.setattr("dogi.cli._run_process", _run_collector(calls, rc=0))
    result = CliRunner().invoke(cli, ["deploy", "--skip-git-pull"])
    assert result.exit_code == 0
    assert "web" in result.output
    assert ["docker", "compose", "logs", "--tail=50", "web"] in calls


def test_deploy_project_dir_option(tmp_path, monkeypatch):
    project = tmp_path / "portfolio"
    project.mkdir()
    _write_compose(project)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("dogi.cli._is_git_repo", lambda _: False)
    calls = []
    monkeypatch.setattr("dogi.cli._run_process", _run_collector(calls, rc=0))
    result = CliRunner().invoke(
        cli,
        ["deploy", "--project-dir", str(project), "--skip-git-pull"],
    )
    assert result.exit_code == 0
    assert calls[0] == ["docker", "compose", "build"]


def test_deploy_compose_file_option(tmp_path, monkeypatch):
    project = tmp_path / "stack"
    project.mkdir()
    compose = project / "custom-compose.yml"
    compose.write_text(
        "services:\n  api:\n    image: alpine\n",
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("dogi.cli._is_git_repo", lambda _: False)
    calls = []
    monkeypatch.setattr("dogi.cli._run_process", _run_collector(calls, rc=0))
    result = CliRunner().invoke(
        cli,
        [
            "deploy",
            "--compose-file",
            str(compose),
            "--project-dir",
            str(project),
            "--service",
            "api",
            "--skip-git-pull",
        ],
    )
    assert result.exit_code == 0
    assert calls[0][:4] == ["docker", "compose", "-f", str(compose.resolve())]
    assert any(call[-2:] == ["--tail=50", "api"] and "logs" in call for call in calls)


def test_deploy_portfolio_preset(tmp_path, monkeypatch):
    portfolio = tmp_path / "portfolio"
    portfolio.mkdir()
    (portfolio / "docker-compose.yml").write_text(
        "name: portfolio\n"
        "services:\n"
        "  nginx:\n    image: nginx:alpine\n"
        "  mysql:\n    image: mysql:8\n",
        encoding="utf-8",
    )
    dogi_dir = tmp_path / "dogi"
    dogi_dir.mkdir()
    (dogi_dir / "docker-compose.yml").write_text(
        "services:\n  app:\n    image: alpine\n",
        encoding="utf-8",
    )
    monkeypatch.chdir(dogi_dir)
    monkeypatch.setattr("dogi.cli._is_git_repo", lambda _: False)
    calls = []
    monkeypatch.setattr("dogi.cli._run_process", _run_collector(calls, rc=0))
    result = CliRunner().invoke(
        cli,
        ["deploy", "--preset", "portfolio", "--skip-git-pull"],
    )
    assert result.exit_code == 0
    assert str(portfolio.resolve()) in result.output
    assert ["docker", "compose", "logs", "--tail=50", "nginx"] in calls


def test_deploy_multiple_services(tmp_path, monkeypatch):
    (tmp_path / "docker-compose.yml").write_text(
        "services:\n  web:\n    image: nginx\n  api:\n    image: alpine\n",
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("dogi.cli._is_git_repo", lambda _: True)
    calls = []
    monkeypatch.setattr("dogi.cli._run_process", _run_collector(calls, rc=0))
    result = CliRunner().invoke(
        cli,
        ["deploy", "--service", "web", "--service", "api", "--skip-git-pull"],
    )
    assert result.exit_code == 0
    assert ["docker", "compose", "logs", "--tail=50", "web"] in calls
    assert ["docker", "compose", "logs", "--tail=50", "api"] in calls


def test_deploy_git_pull_auth_failure_shows_token_guide(tmp_path, monkeypatch):
    _write_compose(tmp_path)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("dogi.cli._is_git_repo", lambda _: True)
    monkeypatch.setattr(
        "dogi.cli._check_git_pull_ready",
        lambda cwd, branch: GitPullCheckResult(
            ok=False,
            error_code="auth_failed",
            message="GitHub 인증에 실패했습니다. token 또는 SSH 키 설정이 필요합니다.",
            stderr="fatal: could not read Username for 'https://github.com'",
            remote_url="https://github.com/user/private.git",
        ),
    )
    result = CliRunner().invoke(cli, ["deploy"])
    assert result.exit_code == 1
    assert "GitHub pull 사전 검사" in result.output
    assert "PAT" in result.output or "token" in result.output.lower()
    assert "--skip-git-pull" in result.output


def test_deploy_git_pull_check_ok_is_reported(tmp_path, monkeypatch):
    _write_compose(tmp_path)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("dogi.cli._is_git_repo", lambda _: True)
    _mock_git_pull_ok(monkeypatch, remote_url="git@github.com:user/repo.git")
    monkeypatch.setattr("dogi.cli._run_process", _run_collector([], rc=0))
    result = CliRunner().invoke(cli, ["deploy", "--skip-build", "--skip-healthcheck"])
    assert result.exit_code == 0
    assert "pull 가능" in result.output
    assert "git@github.com:user/repo.git" in result.output
