import os
import json
import re
import yaml
import click
import requests
from dataclasses import dataclass
from rich.console import Console
from pathlib import Path
import subprocess
from datetime import datetime

console = Console()
SCAN_CACHE_FILE = ".dogi_scan.json"
DEPLOY_LOG_DIR = "logs"
PORTFOLIO_DEFAULT_SERVICE = "nginx"


@click.group()
def cli():
    """Docker/Git CLI. Ollama는 dogi run / scan --use-llm 에서만 선택 사용."""


def _ollama_base_url() -> str:
    for key in ("OLLAMA_BASE_URL", "OLLAMA_HOST", "OLLAMA_URL"):
        value = os.environ.get(key, "").strip()
        if value:
            return value.rstrip("/")
    return "http://localhost:11434"


def _print_ollama_optional_notice() -> None:
    console.print(
        "[dim]Ollama는 선택 기능입니다. deploy/menu/scan(기본)은 Ollama 없이 동작합니다.[/dim]"
    )


@cli.command()
@click.option("--model", default="qwen2:1.5b", show_default=True)
@click.option("--prompt", default="say hello", show_default=True)
@click.option("--timeout", default=180, show_default=True, type=int)
def run(model: str, prompt: str, timeout: int):
    """(선택) Ollama 연결 확인 및 간단 생성 테스트. deploy/menu와 무관."""
    base_url = _ollama_base_url()
    console.print(
        f"[bold cyan]dogi run[/bold cyan]  [dim](Ollama 선택 기능)[/dim]\n"
        f"  endpoint: [cyan]{base_url}[/cyan]"
    )
    try:
        with console.status(
            f"[cyan]Ollama 응답 대기중... model={model} timeout={timeout}s[/cyan]"
        ):
            res = requests.post(
                f"{base_url}/api/generate",
                json={"model": model, "prompt": prompt, "stream": False},
                timeout=timeout,
            )
        res.raise_for_status()
        answer = res.json().get("response", "").strip()
        console.print(f"[green]응답:[/green] {answer}")
    except requests.RequestException as exc:
        console.print(f"[red]Ollama 호출 실패:[/red] {exc}")
        console.print(
            "\n[yellow]Ollama 설치·기동:[/yellow] "
            "https://ollama.com — `ollama pull qwen2:1.5b`"
        )
        _print_ollama_optional_notice()
        raise SystemExit(1)


@dataclass(frozen=True)
class ComposeContext:
    project_dir: Path
    compose_path: Path


@cli.command()
@click.option("--branch", default="main", show_default=True, help="git pull 대상 브랜치")
@click.option(
    "--service",
    "services",
    multiple=True,
    help="헬스체크용 compose 서비스명(복수 지정 가능, 미지정 시 자동 선택)",
)
@click.option("--preset", type=click.Choice(["portfolio"]), help="portfolio 스택 프리셋")
@click.option("--project-dir", default="", help="docker compose project 디렉터리")
@click.option("--compose-file", "-f", default="", help="docker compose 파일 경로")
@click.option("--skip-git-pull", is_flag=True, help="git pull 단계를 생략")
@click.option("--skip-build", is_flag=True, help="docker compose build 단계를 생략")
@click.option("--skip-healthcheck", is_flag=True, help="헬스체크 단계를 생략")
@click.option("--dry-run", is_flag=True, help="명령을 실행하지 않고 예정 단계만 출력")
@click.option("--log-file", default="", help="deploy 로그 파일 경로(미지정 시 logs/ 자동 생성)")
def deploy(
    branch: str,
    services: tuple[str, ...],
    preset: str | None,
    project_dir: str,
    compose_file: str,
    skip_git_pull: bool,
    skip_build: bool,
    skip_healthcheck: bool,
    dry_run: bool,
    log_file: str,
):
    """배포 MVP: git pull -> compose build -> compose up -d -> 상태 확인."""
    start_cwd = _project_root()
    ctx = _resolve_deploy_context(
        start_cwd,
        preset=preset,
        project_dir=project_dir,
        compose_file=compose_file,
    )
    if ctx is None:
        console.print(
            "[red]docker-compose.yml 또는 compose.yml 을 찾을 수 없습니다.[/red]\n"
            "[dim]portfolio 스택: dogi deploy --preset portfolio[/dim]\n"
            "[dim]또는: dogi deploy --project-dir /path/to/portfolio --service nginx[/dim]"
        )
        raise SystemExit(1)

    project_dir_path = ctx.project_dir
    compose_path = ctx.compose_path
    console.print(
        f"[bold cyan]dogi deploy 시작[/bold cyan]\n"
        f"  project: [cyan]{project_dir_path}[/cyan]\n"
        f"  compose: [cyan]{compose_path}[/cyan]"
    )

    if not _is_valid_branch_name(branch):
        console.print(f"[red]유효하지 않은 브랜치명입니다:[/red] {branch}")
        raise SystemExit(1)

    git_cwd = project_dir_path if _is_git_repo(project_dir_path) else start_cwd
    if not skip_git_pull:
        console.print("[bold]GitHub pull 사전 검사[/bold]")
        pull_check = _check_git_pull_ready(git_cwd, branch)
        if not pull_check.ok:
            _print_git_pull_failure(pull_check)
            raise SystemExit(1)
        origin_label = pull_check.remote_url or "origin"
        console.print(f"[green]✓ pull 가능[/green]  origin/{branch}  ({origin_label})")

    compose_services = _load_compose_services(compose_path)
    health_services = _resolve_health_services(services, compose_services, preset=preset)
    if not health_services:
        console.print("[red]헬스체크할 유효한 서비스를 찾지 못했습니다.[/red]")
        raise SystemExit(1)

    resolved_log_file = _resolve_log_path(project_dir_path, log_file)
    _init_deploy_log_file(resolved_log_file, dry_run=dry_run)
    _write_deploy_log(resolved_log_file, f"project_dir={project_dir_path}")
    _write_deploy_log(resolved_log_file, f"compose_file={compose_path}")
    _write_deploy_log(resolved_log_file, f"services={','.join(health_services)}")
    if not skip_git_pull:
        _write_deploy_log(resolved_log_file, f"git_pull_check=ok origin/{branch}")
    _print_deploy_plan(
        branch=branch,
        services=health_services,
        skip_git_pull=skip_git_pull,
        skip_build=skip_build,
        skip_healthcheck=skip_healthcheck,
        dry_run=dry_run,
        compose_path=compose_path,
    )

    def run_step(argv: list[str], *, fail_message: str, cwd: Path | None = None) -> None:
        step_cwd = cwd or project_dir_path
        _write_deploy_log(resolved_log_file, f"$ {' '.join(argv)}")
        if dry_run:
            console.print(f"[dim][dry-run][/dim] {' '.join(argv)}")
            _write_deploy_log(resolved_log_file, "[dry-run] skipped execution")
            return
        rc = _run_process(step_cwd, argv, check=False)
        _write_deploy_log(resolved_log_file, f"exit_code={rc}")
        if rc != 0:
            console.print(f"[red]{fail_message}[/red]")
            _write_deploy_log(resolved_log_file, f"FAILED: {fail_message}")
            raise SystemExit(1)

    def run_compose(*parts: str, fail_message: str) -> None:
        run_step(_compose_argv(ctx, *parts), fail_message=fail_message)

    if not skip_git_pull:
        run_step(
            ["git", "pull", "origin", branch],
            fail_message="git pull 단계 실패",
            cwd=git_cwd,
        )

    if not skip_build:
        run_compose("build", fail_message="docker compose build 단계 실패")

    run_compose("up", "-d", fail_message="docker compose up -d 단계 실패")

    if not skip_healthcheck:
        run_compose("ps", fail_message="헬스체크 실패: docker compose ps 실행 오류")
        for svc in health_services:
            run_compose(
                "logs",
                "--tail=50",
                svc,
                fail_message=f"헬스체크 실패: docker compose logs ({svc}) 실행 오류",
            )

    _write_deploy_log(resolved_log_file, "SUCCESS")
    console.print(f"[green]deploy MVP 완료[/green] (로그: {resolved_log_file})")


def _resolve_log_path(cwd: Path, log_file: str) -> Path:
    if log_file.strip():
        candidate = Path(log_file).expanduser()
        if not candidate.is_absolute():
            candidate = cwd / candidate
        return candidate.resolve()
    return _default_deploy_log_file(cwd)


def _default_deploy_log_file(cwd: Path) -> Path:
    log_dir = cwd / DEPLOY_LOG_DIR
    log_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    return log_dir / f"deploy_{ts}.log"


def _init_deploy_log_file(path: Path, *, dry_run: bool) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        (
            "# dogi deploy log\n"
            f"started_at={datetime.now().isoformat(timespec='seconds')}\n"
            f"dry_run={str(dry_run).lower()}\n"
        ),
        encoding="utf-8",
    )


def _write_deploy_log(path: Path, message: str) -> None:
    with path.open("a", encoding="utf-8") as fp:
        fp.write(f"{datetime.now().isoformat(timespec='seconds')} {message}\n")


def _is_valid_branch_name(branch: str) -> bool:
    """git-check-ref-format의 핵심 규칙을 반영한 브랜치명 검증."""
    candidate = branch.strip()
    if not candidate:
        return False
    if candidate in (".", ".."):
        return False
    if candidate.startswith("/") or candidate.endswith("/") or candidate.endswith("."):
        return False
    if candidate.startswith("-"):
        return False
    if ".." in candidate or "@{" in candidate or "//" in candidate:
        return False
    if any(ch in candidate for ch in (" ", "~", "^", ":", "?", "*", "[", "\\", "\x00")):
        return False
    return True


def _resolve_compose_path(cwd: Path) -> Path | None:
    for name in ("docker-compose.yml", "compose.yml"):
        candidate = cwd / name
        if candidate.exists():
            return candidate
    return None


def _is_portfolio_compose(path: Path) -> bool:
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except Exception:
        return False
    if raw.get("name") == "portfolio":
        return True
    services = raw.get("services")
    if isinstance(services, dict):
        keys = set(str(k) for k in services.keys())
        return {"nginx", "mysql"}.issubset(keys)
    return False


def _find_portfolio_compose(start: Path) -> ComposeContext | None:
    """portfolio/docker-compose.yml 자동 탐색."""
    env_dir = os.environ.get("DOGI_PORTFOLIO_DIR", "").strip()
    candidates: list[Path] = []
    if env_dir:
        candidates.append(Path(env_dir).expanduser())
    cur = start.resolve()
    for _ in range(6):
        candidates.append(cur / "portfolio")
        candidates.append(cur)
        if cur.parent == cur:
            break
        cur = cur.parent
    seen: set[str] = set()
    matches: list[ComposeContext] = []
    for base in candidates:
        key = str(base.resolve())
        if key in seen:
            continue
        seen.add(key)
        compose = _resolve_compose_path(base.resolve())
        if compose is not None and _is_portfolio_compose(compose):
            matches.append(
                ComposeContext(project_dir=base.resolve(), compose_path=compose.resolve())
            )
    if not matches:
        return None
    for ctx in matches:
        if ctx.project_dir.name == "portfolio":
            return ctx
    return matches[0]


def _resolve_deploy_context(
    start_cwd: Path,
    *,
    preset: str | None,
    project_dir: str,
    compose_file: str,
) -> ComposeContext | None:
    if preset == "portfolio":
        found = _find_portfolio_compose(start_cwd)
        if found is not None:
            return found

    env_compose = os.environ.get("DOGI_COMPOSE", "").strip()
    env_project = os.environ.get("DOGI_PROJECT_DIR", "").strip()

    resolved_project = Path(project_dir or env_project or ".").expanduser()
    if not resolved_project.is_absolute():
        resolved_project = (start_cwd / resolved_project).resolve()
    else:
        resolved_project = resolved_project.resolve()

    compose_hint = compose_file.strip() or env_compose
    if compose_hint:
        compose_path = Path(compose_hint).expanduser()
        if not compose_path.is_absolute():
            compose_path = (start_cwd / compose_path).resolve()
        else:
            compose_path = compose_path.resolve()
        if not compose_path.exists():
            return None
        project = resolved_project if project_dir or env_project else compose_path.parent.resolve()
        return ComposeContext(project_dir=project, compose_path=compose_path)

    if project_dir or env_project:
        compose = _resolve_compose_path(resolved_project)
        if compose is None:
            return None
        return ComposeContext(project_dir=resolved_project, compose_path=compose.resolve())

    compose = _resolve_compose_path(start_cwd)
    if compose is None:
        return None
    return ComposeContext(project_dir=start_cwd, compose_path=compose.resolve())


def _compose_argv(ctx: ComposeContext, *parts: str) -> list[str]:
    argv: list[str] = ["docker", "compose"]
    project_dir = ctx.project_dir.resolve()
    compose_path = ctx.compose_path.resolve()
    default_compose = _resolve_compose_path(project_dir)
    if default_compose is None or compose_path != default_compose.resolve():
        argv.extend(["-f", str(compose_path)])
    if default_compose is None or compose_path.parent.resolve() != project_dir:
        argv.extend(["--project-directory", str(project_dir)])
    return argv + list(parts)


def _resolve_health_services(
    requested: tuple[str, ...],
    compose_services: list[str],
    *,
    preset: str | None,
) -> list[str]:
    if not compose_services:
        return []

    raw_names: list[str] = []
    if requested:
        for item in requested:
            raw_names.extend(part.strip() for part in item.split(",") if part.strip())
    elif preset == "portfolio":
        raw_names = [PORTFOLIO_DEFAULT_SERVICE]
    else:
        if "app" in compose_services:
            raw_names = ["app"]
        else:
            raw_names = [compose_services[0]]
            console.print(
                f"[yellow]기본 서비스 'app' 없음 → '{compose_services[0]}' 로 헬스체크[/yellow]"
            )

    resolved: list[str] = []
    for name in raw_names:
        svc = _sanitize_service_name(name)
        if not svc:
            console.print(f"[red]유효하지 않은 서비스명입니다:[/red] {name}")
            raise SystemExit(1)
        if svc not in compose_services:
            console.print(
                f"[red]서비스 '{svc}'가 compose 파일에 없습니다.[/red] "
                f"(사용 가능: {', '.join(compose_services)})"
            )
            raise SystemExit(1)
        if svc not in resolved:
            resolved.append(svc)
    return resolved


def _load_compose_services(path: Path) -> list[str]:
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except Exception:
        return []
    services = raw.get("services")
    if isinstance(services, dict):
        return [str(k).strip() for k in services.keys() if str(k).strip()]
    return []


def _print_deploy_plan(
    *,
    branch: str,
    services: list[str],
    skip_git_pull: bool,
    skip_build: bool,
    skip_healthcheck: bool,
    dry_run: bool,
    compose_path: Path,
) -> None:
    service_label = ", ".join(services)
    planned_steps: list[tuple[str, bool]] = [
        (f"git pull origin {branch}", not skip_git_pull),
        (f"docker compose -f {compose_path.name} build", not skip_build),
        ("docker compose up -d", True),
        ("docker compose ps", not skip_healthcheck),
    ]
    if not skip_healthcheck:
        for svc in services:
            planned_steps.append((f"docker compose logs --tail=50 {svc}", True))
    mode = "DRY-RUN" if dry_run else "EXECUTE"
    console.print(f"[bold]deploy plan ({mode})[/bold]  services: [cyan]{service_label}[/cyan]")
    for idx, (step, enabled) in enumerate(planned_steps, start=1):
        mark = "✓" if enabled else "-"
        console.print(f"  {idx}. {mark} {step}")


def _safe_project_name(path: Path) -> str:
    return path.name.replace(" ", "-").lower()


def _is_git_repo(path: Path) -> bool:
    return (path / ".git").exists()


def _git_default_branch(path: Path) -> str:
    try:
        result = subprocess.run(
            ["git", "branch", "--show-current"],
            cwd=str(path),
            check=True,
            capture_output=True,
            text=True,
        )
        branch = result.stdout.strip()
        return branch or "main"
    except Exception:
        return "main"


@dataclass(frozen=True)
class GitPullCheckResult:
    ok: bool
    error_code: str = ""
    message: str = ""
    stderr: str = ""
    remote_url: str = ""


def _git_remote_url(cwd: Path, remote: str = "origin") -> str:
    result = subprocess.run(
        ["git", "remote", "get-url", remote],
        cwd=str(cwd),
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        return ""
    return result.stdout.strip()


def _is_https_remote(url: str) -> bool:
    return url.startswith("https://") or url.startswith("http://")


def _is_ssh_remote(url: str) -> bool:
    return url.startswith("git@") or url.startswith("ssh://")


def _looks_like_git_auth_failure(stderr: str) -> bool:
    lower = stderr.lower()
    markers = (
        "authentication failed",
        "invalid username or password",
        "could not read username",
        "could not read password",
        "permission denied (publickey)",
        "permission denied",
        "terminal prompts disabled",
        "support for password authentication was removed",
        "access denied",
        "denied to",
        "http 401",
        "http 403",
        "401 unauthorized",
        "403 forbidden",
    )
    return any(marker in lower for marker in markers)


def _check_git_pull_ready(cwd: Path, branch: str) -> GitPullCheckResult:
    """git pull 전 origin 접근·인증·브랜치 존재 여부를 검사."""
    if not _is_git_repo(cwd):
        return GitPullCheckResult(
            ok=False,
            error_code="not_repo",
            message="git pull 단계 실행 불가: 현재 경로가 Git 저장소가 아닙니다.",
        )

    if not _git_has_remote(cwd, "origin"):
        return GitPullCheckResult(
            ok=False,
            error_code="no_remote",
            message="git pull 단계 실행 불가: origin remote가 설정되지 않았습니다.",
        )

    remote_url = _git_remote_url(cwd, "origin")
    try:
        result = subprocess.run(
            ["git", "ls-remote", "--heads", "origin", branch],
            cwd=str(cwd),
            capture_output=True,
            text=True,
            timeout=30,
        )
    except subprocess.TimeoutExpired:
        return GitPullCheckResult(
            ok=False,
            error_code="network_timeout",
            message="GitHub 연결 시간 초과: origin에 접근하지 못했습니다.",
            remote_url=remote_url,
        )
    except FileNotFoundError:
        return GitPullCheckResult(
            ok=False,
            error_code="git_missing",
            message="git 명령을 찾을 수 없습니다. Git 설치 후 다시 시도하세요.",
        )

    stderr = (result.stderr or result.stdout or "").strip()
    if result.returncode != 0:
        if _looks_like_git_auth_failure(stderr):
            return GitPullCheckResult(
                ok=False,
                error_code="auth_failed",
                message="GitHub 인증에 실패했습니다. token 또는 SSH 키 설정이 필요합니다.",
                stderr=stderr,
                remote_url=remote_url,
            )
        return GitPullCheckResult(
            ok=False,
            error_code="remote_unreachable",
            message="origin remote에 접근하지 못했습니다.",
            stderr=stderr,
            remote_url=remote_url,
        )

    if not result.stdout.strip():
        return GitPullCheckResult(
            ok=False,
            error_code="branch_not_found",
            message=f"origin에 '{branch}' 브랜치가 없습니다.",
            remote_url=remote_url,
        )

    return GitPullCheckResult(ok=True, remote_url=remote_url)


def _print_git_pull_failure(check: GitPullCheckResult) -> None:
    console.print(f"[red]{check.message}[/red]")
    if check.stderr:
        console.print(f"[dim]git: {check.stderr}[/dim]")
    if check.remote_url:
        console.print(f"[dim]origin: {check.remote_url}[/dim]")

    console.print("\n[bold]GitHub 연동 방법[/bold]")

    if check.error_code == "no_remote":
        console.print("  1) git remote add origin https://github.com/USER/REPO.git")
        console.print("  2) 또는: git remote add origin git@github.com:USER/REPO.git")
    elif check.remote_url and _is_ssh_remote(check.remote_url):
        console.print("  SSH remote (git@github.com:...)")
        console.print("  1) ssh-keygen -t ed25519 -C \"your_email@example.com\"")
        console.print("  2) cat ~/.ssh/id_ed25519.pub")
        console.print("  3) GitHub → Settings → SSH and GPG keys → New SSH key")
        console.print("  4) ssh -T git@github.com")
    else:
        console.print("  HTTPS remote (https://github.com/...) — PAT(Personal Access Token) 필요")
        console.print("  1) GitHub → Settings → Developer settings → Personal access tokens")
        console.print("     → Fine-grained 또는 classic token 생성 (repo 권한)")
        console.print("  2) gh auth login")
        console.print("     또는 git pull 1회 실행 후 username + PAT 입력")
        console.print("  3) credential 저장:")
        console.print("     git config --global credential.helper store")
        console.print("  4) CI/비대화형: export GH_TOKEN=<PAT> 후 gh auth setup-git")

    console.print("\n[dim]pull 없이 로컬 코드만 배포: dogi deploy --skip-git-pull[/dim]")


def _scan_project_state(project_dir: Path) -> dict[str, object]:
    return {
        "project_name": _safe_project_name(project_dir),
        "git_repo": _is_git_repo(project_dir),
        "docker_compose_exists": (project_dir / "docker-compose.yml").exists() or (project_dir / "compose.yml").exists(),
        "dockerfile_exists": (project_dir / "Dockerfile").exists(),
        "has_package_json": (project_dir / "package.json").exists(),
        "has_pyproject_toml": (project_dir / "pyproject.toml").exists(),
        "has_requirements_txt": (project_dir / "requirements.txt").exists(),
    }


def _rules_runtime_hint(state: dict[str, object]) -> dict[str, str]:
    """프로젝트 파일 규칙 기반 docker 런타임 힌트 (Ollama 불필요)."""
    if state.get("has_package_json"):
        return {"image": "node:20-alpine", "command": "npm install && npm run dev", "service": "app"}
    if state.get("has_requirements_txt"):
        return {
            "image": "python:3.11-slim",
            "command": "pip install -r requirements.txt && sleep infinity",
            "service": "app",
        }
    if state.get("has_pyproject_toml"):
        return {"image": "python:3.11-slim", "command": "pip install -e . && sleep infinity", "service": "app"}
    return {"image": "ubuntu:22.04", "command": "sleep infinity", "service": "app"}


def _ollama_runtime_hint(project_dir: Path, state: dict[str, object]) -> dict[str, str]:
    """Ollama로 프로젝트 런타임 힌트를 추론. 실패 시 규칙 기반 fallback."""
    fallback = _rules_runtime_hint(state)

    prompt = (
        "프로젝트 파일 상태를 보고 docker-compose 기본 런타임을 JSON으로만 답하세요. "
        "키는 image, command, service 만 허용합니다.\n"
        f"path={project_dir}\n"
        f"state={json.dumps(state, ensure_ascii=False)}"
    )
    try:
        res = requests.post(
            f"{_ollama_base_url()}/api/generate",
            json={"model": "qwen2:1.5b", "prompt": prompt, "stream": False},
            timeout=20,
        )
        res.raise_for_status()
        raw = res.json().get("response", "").strip()
        start = raw.find("{")
        end = raw.rfind("}")
        if start == -1 or end == -1:
            return fallback
        parsed = json.loads(raw[start : end + 1])
        image = str(parsed.get("image", fallback["image"])).strip() or fallback["image"]
        command = str(parsed.get("command", fallback["command"])).strip() or fallback["command"]
        service = str(parsed.get("service", fallback["service"])).strip() or fallback["service"]
        image = _sanitize_image_name(image)
        service = _sanitize_service_name(service)
        command = _sanitize_shell_command(command)
        return {"image": image, "command": command, "service": service}
    except Exception:
        return fallback


def _resolve_runtime_hint(
    project_dir: Path,
    state: dict[str, object],
    *,
    use_llm: bool,
) -> tuple[dict[str, str], str]:
    rules = _rules_runtime_hint(state)
    if not use_llm:
        return rules, "rules"
    llm_hint = _ollama_runtime_hint(project_dir, state)
    if llm_hint == rules:
        return rules, "rules"
    return llm_hint, "ollama"


def _load_scan_cache(cwd: Path) -> dict[str, object]:
    path = cwd / SCAN_CACHE_FILE
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _sanitize_service_name(name: str) -> str:
    """compose 서비스명 화이트리스트 검증: [a-z0-9_-]+"""
    normalized = name.strip().lower()
    if not normalized:
        return "app"
    if re.fullmatch(r"[a-z0-9_-]+", normalized):
        return normalized
    # 허용 문자만 남기고 연속 구분자는 1개로 축약
    cleaned = re.sub(r"[^a-z0-9_-]+", "-", normalized)
    cleaned = re.sub(r"[-_]{2,}", "-", cleaned).strip("-_")
    return cleaned or "app"


def _sanitize_shell_command(command: str) -> str:
    """멀티라인/널 문자를 제거하고 단일 라인 command로 정리."""
    cleaned = command.replace("\x00", "").replace("\r", " ").replace("\n", " ").strip()
    return cleaned or "sleep infinity"


def _sanitize_image_name(image: str) -> str:
    """간단한 Docker image whitelist 검증."""
    candidate = image.strip().lower()
    if not candidate:
        return "ubuntu:22.04"
    if re.fullmatch(
        r"[a-z0-9]+([._-][a-z0-9]+)*(?:/[a-z0-9]+([._-][a-z0-9]+)*)*(?::[a-z0-9][a-z0-9._-]{0,127})?",
        candidate,
    ):
        return candidate
    return "ubuntu:22.04"


def _run_git_init(cwd: Path) -> bool:
    """현재 경로에 git init 후 기본 브랜치 이름을 main으로 맞춤. 성공 시 True."""
    if _is_git_repo(cwd):
        console.print("[yellow]이미 Git 저장소입니다.[/yellow]")
        return False

    rc = _run_process(cwd, ["git", "init"], check=False)
    if rc != 0:
        console.print("[red]git init에 실패했습니다.[/red]")
        return False

    # 커밋 전에는 브랜치 ref가 없을 수 있어 symbolic-ref로 main을 먼저 지정
    sym = subprocess.run(
        ["git", "symbolic-ref", "HEAD", "refs/heads/main"],
        cwd=str(cwd),
        capture_output=True,
        text=True,
    )
    if sym.returncode != 0:
        for argv in (["git", "branch", "-M", "main"], ["git", "branch", "-m", "main"]):
            r = subprocess.run(argv, cwd=str(cwd), capture_output=True, text=True)
            if r.returncode == 0:
                break

    branch = _git_default_branch(cwd)
    proj = _safe_project_name(cwd)
    console.print("[green]git init을 완료했습니다.[/green]")
    console.print(f"[dim]프로젝트 이름: {proj} · 현재 브랜치: {branch}[/dim]")
    return True


@cli.command()
@click.option(
    "--use-llm",
    is_flag=True,
    help="Ollama로 런타임 힌트 생성 (기본: 규칙 기반, Ollama 설치 불필요)",
)
def scan(use_llm: bool):
    """현재 디렉토리를 스캔하고 DOGI_COMMANDS.txt를 생성 (Ollama 선택)."""
    _run_scan(_project_root(), use_llm=use_llm)


def _run_scan(project_dir: Path, *, use_llm: bool = False) -> None:
    state = _scan_project_state(project_dir)
    project_name = str(state["project_name"])
    output_file = project_dir / "DOGI_COMMANDS.txt"
    runtime_hint, hint_source = _resolve_runtime_hint(project_dir, state, use_llm=use_llm)
    if use_llm and hint_source == "rules":
        console.print(
            "[yellow]Ollama 힌트 미사용 → 규칙 기반 fallback[/yellow] "
            "(Ollama 미기동·모델 부재·타임아웃)"
        )
    elif hint_source == "ollama":
        console.print("[green]Ollama 런타임 힌트 적용[/green]")
    else:
        console.print("[dim]규칙 기반 런타임 힌트 (Ollama 불필요)[/dim]")
    scan_cache = {
        "runtime_hint": runtime_hint,
        "runtime_hint_source": hint_source,
        "state": state,
        "generated_at": datetime.now().isoformat(timespec="seconds"),
    }
    (project_dir / SCAN_CACHE_FILE).write_text(
        json.dumps(scan_cache, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    docker_compose_exists = bool(state["docker_compose_exists"])
    dockerfile_exists = bool(state["dockerfile_exists"])
    git_repo = bool(state["git_repo"])
    default_branch = _git_default_branch(project_dir) if git_repo else "main"
    hint_label = "Ollama" if hint_source == "ollama" else "규칙 기반"
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    content = f"""# DOGI Scan Commands
생성 시각: {now}
프로젝트 경로: {project_dir}
프로젝트 이름: {project_name}

[스캔 결과]
- git 저장소: {"YES" if git_repo else "NO"}
- docker-compose 파일: {"YES" if docker_compose_exists else "NO"}
- Dockerfile: {"YES" if dockerfile_exists else "NO"}
- 런타임 힌트 ({hint_label}): image={runtime_hint["image"]}, service={runtime_hint["service"]}

==================================================
1) 기본 환경 점검
==================================================
pwd
ls -la
python3 --version
git --version
docker --version
docker compose version

==================================================
2) Docker Compose 실행 명령 템플릿
==================================================
# compose 파일이 있으면
docker compose config
docker compose build
docker compose up -d
docker compose ps
docker compose logs -f --tail=200

# 컨테이너 쉘 접속 예시
docker compose exec app sh
# 또는 이름 직접 지정
docker exec -it {project_name}-app-1 sh

# 정리
docker compose down

==================================================
3) Dockerfile 기반 단독 실행 템플릿
==================================================
docker build -t {project_name}:local .
docker run -d --name {project_name} -p 8000:8000 {project_name}:local
docker logs -f {project_name}
docker exec -it {project_name} sh
docker rm -f {project_name}

==================================================
4) Git 브랜치/Push/Merge 템플릿
==================================================
"""

    if git_repo:
        content += f"""# 현재 브랜치 확인
git status
git branch

# 작업 브랜치 생성/전환
git checkout -b feature/{project_name}-setup

# 변경 반영
git add .
git commit -m "setup: add docker/git command templates via dogi scan"

# 원격 반영
git push -u origin feature/{project_name}-setup

# 기본 브랜치로 병합(로컬 기준 예시)
git checkout {default_branch}
git pull origin {default_branch}
git merge --no-ff feature/{project_name}-setup
git push origin {default_branch}
"""
    else:
        content += """# 현재 경로는 git 저장소가 아닙니다.
git init
git add .
git commit -m "chore: initialize repository"
git branch -M main
git remote add origin <YOUR_REMOTE_URL>
git push -u origin main
"""

    content += f"""
==================================================
5) 선택: 초기 docker-compose.yml 생성 템플릿
==================================================
cat > docker-compose.yml <<'EOF'
services:
  app:
    image: python:3.11-slim
    working_dir: /workspace
    volumes:
      - ./:/workspace
    command: bash -lc "python -V && sleep infinity"
EOF

docker compose up -d
docker compose exec app sh

==================================================
주의사항
==================================================
- merge/push 전에 반드시 git status와 diff를 확인하세요.
- 운영 서버에서는 branch protection / PR merge를 권장합니다.
"""

    output_file.write_text(content, encoding="utf-8")
    console.print(f"[green]스캔 완료:[/green] {output_file}")
    console.print("[cyan]생성된 템플릿 파일을 열어 프로젝트에 맞게 명령을 수정해 사용하세요.[/cyan]")


def _project_root() -> Path:
    return Path.cwd().resolve()


def _run_process(
    cwd: Path,
    argv: list[str],
    *,
    check: bool = False,
    env: dict[str, str] | None = None,
) -> int:
    """서브프로세스 실행 후 출력 표시. 반환값: exit code."""
    console.print(f"[dim]$ {' '.join(argv)}[/dim]")
    try:
        result = subprocess.run(
            argv,
            cwd=str(cwd),
            text=True,
            capture_output=True,
            env=env,
        )
    except FileNotFoundError as exc:
        console.print(f"[red]명령을 찾을 수 없음:[/red] {exc}")
        return 127

    if result.stdout:
        console.print(result.stdout.rstrip())
    if result.stderr:
        console.print(f"[yellow]{result.stderr.rstrip()}[/yellow]")
    if check and result.returncode != 0:
        console.print(f"[red]종료 코드 {result.returncode}[/red]")
    return result.returncode


def _env_menu(cwd: Path) -> None:
    project_name = _safe_project_name(cwd)
    compose = (cwd / "docker-compose.yml").exists() or (cwd / "compose.yml").exists()
    dockerfile = (cwd / "Dockerfile").exists()
    git_ok = _is_git_repo(cwd)

    console.print("\n[bold cyan]── 프로젝트 요약 ──[/bold cyan]")
    console.print(f"경로: {cwd}")
    console.print(f"이름: {project_name}")
    console.print(f"Git 저장소: {'예' if git_ok else '아니오'}")
    console.print(f"Compose 파일: {'예' if compose else '아니오'}")
    console.print(f"Dockerfile: {'예' if dockerfile else '아니오'}")

    console.print("\n[bold cyan]── 버전 / 환경 명령 실행 ──[/bold cyan]")
    for argv in (
        ["pwd"],
        ["python3", "--version"],
        ["git", "--version"],
        ["docker", "--version"],
        ["docker", "compose", "version"],
    ):
        _run_process(cwd, argv)


def _detect_project_runtime(cwd: Path) -> tuple[str, str, str]:
    """프로젝트 파일을 기준으로 런타임 이미지/기본명령/서비스명을 추론."""
    cache = _load_scan_cache(cwd)
    runtime_hint = cache.get("runtime_hint") if isinstance(cache, dict) else None
    if isinstance(runtime_hint, dict):
        image = _sanitize_image_name(str(runtime_hint.get("image", "")).strip())
        command = _sanitize_shell_command(str(runtime_hint.get("command", "")).strip())
        service = _sanitize_service_name(str(runtime_hint.get("service", "")).strip())
        if image and command and service:
            return (image, command, service)
    if (cwd / "package.json").exists():
        return ("node:20-alpine", "npm install && npm run dev", "app")
    if (cwd / "requirements.txt").exists():
        return ("python:3.11-slim", "pip install -r requirements.txt && sleep infinity", "app")
    if (cwd / "pyproject.toml").exists():
        return ("python:3.11-slim", "pip install -e . && sleep infinity", "app")
    return ("ubuntu:22.04", "sleep infinity", "app")


def _create_compose_for_project(cwd: Path) -> None:
    image, command, service = _detect_project_runtime(cwd)
    image = _sanitize_image_name(image)
    service = _sanitize_service_name(service)
    command = _sanitize_shell_command(command)
    compose_path = cwd / "docker-compose.yml"
    if compose_path.exists() or (cwd / "compose.yml").exists():
        console.print("[yellow]이미 Compose 파일이 있습니다.[/yellow]")
        return

    content = (
        "services:\n"
        f"  {service}:\n"
        f"    image: {image}\n"
        "    working_dir: /workspace\n"
        "    volumes:\n"
        "      - ./:/workspace\n"
        "    command:\n"
        "      - sh\n"
        "      - -lc\n"
        f"      - {json.dumps(command, ensure_ascii=False)}\n"
    )
    compose_path.write_text(content, encoding="utf-8")
    console.print(f"[green]생성 완료:[/green] {compose_path}")


def _resolve_compose_context(cwd: Path) -> ComposeContext | None:
    compose = _resolve_compose_path(cwd)
    if compose is None:
        return None
    return ComposeContext(project_dir=cwd.resolve(), compose_path=compose.resolve())


def _docker_menu(cwd: Path) -> None:
    while True:
        compose_exists = (cwd / "docker-compose.yml").exists() or (cwd / "compose.yml").exists()
        if not compose_exists:
            console.print("\n[bold magenta]── Docker Compose (파일 없음) ──[/bold magenta]")
            console.print("  1) docker-compose.yml 생성 (프로젝트 자동 파악)")
            console.print("  0) 상위 메뉴")
            choice = input("번호 선택: ").strip()
            if choice == "0":
                break
            if choice == "1":
                _create_compose_for_project(cwd)
            else:
                console.print("[yellow]잘못된 번호입니다.[/yellow]")
            continue

        console.print("\n[bold magenta]── Docker Compose ──[/bold magenta]")
        console.print("  1) docker compose config")
        console.print("  2) docker compose build")
        console.print("  3) docker compose up -d")
        console.print("  4) docker compose ps")
        console.print("  5) docker compose logs --tail=200")
        console.print("  6) docker compose down")
        console.print("  7) docker compose exec (쉘: 서비스명 입력)")
        console.print("  0) 상위 메뉴")
        choice = input("번호 선택: ").strip()

        if choice == "0":
            break
        if choice == "1":
            ctx = _resolve_compose_context(cwd)
            if ctx:
                _run_process(cwd, _compose_argv(ctx, "config"))
            else:
                _run_process(cwd, ["docker", "compose", "config"])
        elif choice == "2":
            ctx = _resolve_compose_context(cwd)
            argv = _compose_argv(ctx, "build") if ctx else ["docker", "compose", "build"]
            _run_process(cwd, argv)
        elif choice == "3":
            ctx = _resolve_compose_context(cwd)
            argv = _compose_argv(ctx, "up", "-d") if ctx else ["docker", "compose", "up", "-d"]
            _run_process(cwd, argv)
        elif choice == "4":
            ctx = _resolve_compose_context(cwd)
            argv = _compose_argv(ctx, "ps") if ctx else ["docker", "compose", "ps"]
            _run_process(cwd, argv)
        elif choice == "5":
            ctx = _resolve_compose_context(cwd)
            argv = _compose_argv(ctx, "logs", "--tail=200") if ctx else ["docker", "compose", "logs", "--tail=200"]
            _run_process(cwd, argv)
        elif choice == "6":
            if input("정말 down 할까요? (y/N): ").strip().lower() == "y":
                ctx = _resolve_compose_context(cwd)
                argv = _compose_argv(ctx, "down") if ctx else ["docker", "compose", "down"]
                _run_process(cwd, argv)
        elif choice == "7":
            svc = input("서비스 이름 [기본 app]: ").strip() or "app"
            shell = input("쉘 [기본 sh]: ").strip() or "sh"
            ctx = _resolve_compose_context(cwd)
            base = _compose_argv(ctx, "exec", "-it", svc, shell) if ctx else ["docker", "compose", "exec", "-it", svc, shell]
            _run_process(cwd, base)
        else:
            console.print("[yellow]잘못된 번호입니다.[/yellow]")


def _git_has_remote(cwd: Path, name: str) -> bool:
    r = subprocess.run(
        ["git", "remote", "get-url", name],
        cwd=str(cwd),
        capture_output=True,
        text=True,
    )
    return r.returncode == 0


def _git_has_commit(cwd: Path) -> bool:
    r = subprocess.run(
        ["git", "rev-parse", "--verify", "HEAD"],
        cwd=str(cwd),
        capture_output=True,
        text=True,
    )
    return r.returncode == 0


def _git_has_upstream(cwd: Path) -> bool:
    """현재 브랜치 upstream 존재 여부."""
    r = subprocess.run(
        ["git", "rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}"],
        cwd=str(cwd),
        capture_output=True,
        text=True,
    )
    return r.returncode == 0 and bool(r.stdout.strip())


def _should_show_github_upload_menu(cwd: Path) -> bool:
    """초기 프로젝트(업로드 전)일 때만 GitHub 업로드 메뉴를 노출."""
    if not _is_git_repo(cwd):
        return True
    if not _git_has_remote(cwd, "origin"):
        return True
    return not _git_has_upstream(cwd)


def _ensure_main_branch(cwd: Path) -> bool:
    """현재 저장소의 기본 브랜치를 main으로 맞춤."""
    # 초기 커밋 전(unborn) 저장소에서는 branch -M가 실패할 수 있어 HEAD를 직접 main으로 지정.
    sym = subprocess.run(
        ["git", "symbolic-ref", "HEAD", "refs/heads/main"],
        cwd=str(cwd),
        capture_output=True,
        text=True,
    )
    if sym.returncode == 0:
        return True
    return _run_process(cwd, ["git", "branch", "-M", "main"], check=False) == 0


def _github_upload_wizard(cwd: Path) -> None:
    """GitHub 저장소 URL을 받은 뒤 origin 설정 → branch -M main → push -u."""
    console.print("\n[bold blue]── GitHub에 업로드 ──[/bold blue]")
    if not _is_git_repo(cwd):
        console.print(
            "[red]Git 저장소가 아닙니다. 메인 메뉴에서 3) Git → git init 후 다시 시도하세요.[/red]"
        )
        return

    console.print("[dim]예: https://github.com/USER/REPO.git (또는 .git 없이 URL)[/dim]")
    url = input("GitHub 저장소 URL: ").strip().rstrip("/")
    if not url:
        console.print("[yellow]URL이 비어 있어 취소했습니다.[/yellow]")
        return

    if _git_has_remote(cwd, "origin"):
        rc = _run_process(cwd, ["git", "remote", "set-url", "origin", url], check=False)
    else:
        rc = _run_process(cwd, ["git", "remote", "add", "origin", url], check=False)
    if rc != 0:
        console.print("[red]origin 설정에 실패했습니다.[/red]")
        return

    if not _ensure_main_branch(cwd):
        console.print("[red]git branch -M main 에 실패했습니다.[/red]")
        return

    if not _git_has_commit(cwd):
        console.print(
            "[yellow]아직 커밋이 없어 push할 수 없습니다. 3) Git 메뉴에서 먼저 "
            "`git add . + commit`을 실행한 뒤 다시 시도하세요.[/yellow]"
        )
        return

    console.print(
        "[cyan]git push 실행 중… (인증 실패 시 PAT·SSH 또는 `gh auth login` 을 확인하세요)[/cyan]"
    )
    push_env = os.environ.copy()
    push_env.pop("GIT_ASKPASS", None)
    push_env["GIT_TERMINAL_PROMPT"] = "1"
    rc_push = _run_process(
        cwd,
        ["git", "-c", "credential.helper=", "push", "-u", "origin", "main"],
        env=push_env,
    )
    if rc_push != 0:
        console.print(
            "[yellow]push가 실패했습니다. Cursor/VS Code 전용 credential helper 소켓 오류면, "
            "일반 터미널에서 같은 명령을 실행하거나 `git config --global credential.helper store` 등을 검토하세요.[/yellow]"
        )


def _git_menu(cwd: Path) -> None:
    while True:
        if not _is_git_repo(cwd):
            console.print("\n[bold green]── Git (저장소 없음) ──[/bold green]")
            console.print("  1) git init (현재 폴더, 프로젝트 폴더명 기준 · 기본 브랜치 main)")
            console.print("  0) 상위 메뉴")
            choice = input("번호 선택: ").strip()
            if choice == "0":
                break
            if choice == "1":
                _run_git_init(cwd)
            else:
                console.print("[yellow]잘못된 번호입니다.[/yellow]")
            continue

        console.print("\n[bold green]── Git ──[/bold green]")
        console.print("  1) git status")
        console.print("  2) git branch -a")
        console.print("  3) git remote -v")
        console.print("  4) git pull")
        console.print("  5) git add . + commit (메시지 입력)")
        console.print("  6) git push (현재 브랜치)")
        console.print("  7) git checkout -b (새 브랜치)")
        console.print("  8) git merge (브랜치 지정)")
        console.print("  9) remote add origin (GitHub 저장소 URL)")
        console.print(" 10) push -u origin (빈 repo 첫 업로드·upstream 설정, 브랜치 기본 main)")
        console.print("  0) 상위 메뉴")
        choice = input("번호 선택: ").strip()

        if choice == "0":
            break
        if choice == "1":
            _run_process(cwd, ["git", "status"])
        elif choice == "2":
            _run_process(cwd, ["git", "branch", "-a"])
        elif choice == "3":
            _run_process(cwd, ["git", "remote", "-v"])
        elif choice == "4":
            _run_process(cwd, ["git", "pull"])
        elif choice == "5":
            msg = input("커밋 메시지: ").strip()
            if not msg:
                console.print("[yellow]메시지가 비어 있어 취소했습니다.[/yellow]")
                continue
            if _run_process(cwd, ["git", "add", "."]) != 0:
                continue
            _run_process(cwd, ["git", "commit", "-m", msg])
        elif choice == "6":
            _run_process(cwd, ["git", "push"])
        elif choice == "7":
            name = input("새 브랜치 이름: ").strip()
            if not name:
                console.print("[yellow]이름이 비어 있어 취소했습니다.[/yellow]")
                continue
            _run_process(cwd, ["git", "checkout", "-b", name])
        elif choice == "8":
            branch = input("병합할 브랜치 이름: ").strip()
            if not branch:
                console.print("[yellow]브랜치가 비어 있어 취소했습니다.[/yellow]")
                continue
            _run_process(cwd, ["git", "merge", branch])
        elif choice == "9":
            console.print("[dim]예: https://github.com/USER/REPO.git[/dim]")
            url = input("origin URL: ").strip()
            if not url:
                console.print("[yellow]URL이 비어 있어 취소했습니다.[/yellow]")
                continue
            rc = _run_process(cwd, ["git", "remote", "add", "origin", url], check=False)
            if rc != 0:
                console.print(
                    "[yellow]이미 origin이 있으면 터미널에서 "
                    "`git remote set-url origin <URL>` 로 바꿀 수 있습니다.[/yellow]"
                )
        elif choice == "10":
            branch = input("푸시할 브랜치 [기본 main]: ").strip() or "main"
            _run_process(cwd, ["git", "push", "-u", "origin", branch])
        else:
            console.print("[yellow]잘못된 번호입니다.[/yellow]")


@cli.command()
def menu():
    """번호로 환경 확인 / Docker Compose / Git 명령을 실행합니다. (프로젝트 디렉토리에서 실행)"""
    cwd = _project_root()
    console.print(f"[bold]dogi menu[/bold]  작업 경로: [cyan]{cwd}[/cyan]")

    while True:
        show_github_upload = _should_show_github_upload_menu(cwd)
        console.print("\n[bold]── 메인 메뉴 ──[/bold]")
        console.print("  1) 프로젝트 환경 확인")
        console.print("  2) Docker Compose")
        console.print("  3) Git")
        console.print("  4) 프로젝트 스캔 (DOGI_COMMANDS.txt 생성)")
        if show_github_upload:
            console.print("  5) GitHub에 업로드 (URL → branch -M main → push -u origin main)")
        console.print("  0) 종료")
        choice = input("번호 선택: ").strip()

        if choice == "0":
            console.print("[dim]종료합니다.[/dim]")
            break
        if choice == "1":
            _env_menu(cwd)
        elif choice == "2":
            _docker_menu(cwd)
        elif choice == "3":
            _git_menu(cwd)
        elif choice == "4":
            _run_scan(cwd)
        elif choice == "5" and show_github_upload:
            _github_upload_wizard(cwd)
        else:
            console.print("[yellow]잘못된 번호입니다.[/yellow]")


if __name__ == "__main__":
    cli()
