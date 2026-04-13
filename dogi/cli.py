import click
import requests
from rich.console import Console
from pathlib import Path
import subprocess
from datetime import datetime

console = Console()


@click.group()
def cli():
    """dogi CLI entrypoint."""


@cli.command()
@click.option("--model", default="qwen2:1.5b", show_default=True)
@click.option("--prompt", default="say hello", show_default=True)
@click.option("--timeout", default=180, show_default=True, type=int)
def run(model: str, prompt: str, timeout: int):
    """Ollama 연결 확인 및 간단 분석 실행."""
    console.print("[bold cyan]dogi run 시작[/bold cyan]")
    try:
        with console.status(
            f"[cyan]Ollama 응답 대기중... model={model} timeout={timeout}s[/cyan]"
        ):
            res = requests.post(
                "http://localhost:11434/api/generate",
                json={"model": model, "prompt": prompt, "stream": False},
                timeout=timeout,
            )
        res.raise_for_status()
        answer = res.json().get("response", "").strip()
        console.print(f"[green]응답:[/green] {answer}")
    except requests.RequestException as exc:
        console.print(f"[red]Ollama 호출 실패:[/red] {exc}")
        raise SystemExit(1)


@cli.command()
def deploy():
    """추후 git pull / docker build 자동화용 placeholder."""
    console.print("[yellow]deploy 명령은 추후 구현 예정입니다.[/yellow]")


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
def scan():
    """현재 디렉토리를 스캔하고 DOGI_COMMANDS.txt를 생성."""
    project_dir = Path(".").resolve()
    project_name = _safe_project_name(project_dir)
    output_file = project_dir / "DOGI_COMMANDS.txt"

    docker_compose_exists = (project_dir / "docker-compose.yml").exists() or (project_dir / "compose.yml").exists()
    dockerfile_exists = (project_dir / "Dockerfile").exists()
    git_repo = _is_git_repo(project_dir)
    default_branch = _git_default_branch(project_dir) if git_repo else "main"
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    content = f"""# DOGI Scan Commands
생성 시각: {now}
프로젝트 경로: {project_dir}
프로젝트 이름: {project_name}

[스캔 결과]
- git 저장소: {"YES" if git_repo else "NO"}
- docker-compose 파일: {"YES" if docker_compose_exists else "NO"}
- Dockerfile: {"YES" if dockerfile_exists else "NO"}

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


def _run_process(cwd: Path, argv: list[str], *, check: bool = False) -> int:
    """서브프로세스 실행 후 출력 표시. 반환값: exit code."""
    console.print(f"[dim]$ {' '.join(argv)}[/dim]")
    try:
        result = subprocess.run(
            argv,
            cwd=str(cwd),
            text=True,
            capture_output=True,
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


def _docker_menu(cwd: Path) -> None:
    while True:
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
            _run_process(cwd, ["docker", "compose", "config"])
        elif choice == "2":
            _run_process(cwd, ["docker", "compose", "build"])
        elif choice == "3":
            _run_process(cwd, ["docker", "compose", "up", "-d"])
        elif choice == "4":
            _run_process(cwd, ["docker", "compose", "ps"])
        elif choice == "5":
            _run_process(cwd, ["docker", "compose", "logs", "--tail=200"])
        elif choice == "6":
            if input("정말 down 할까요? (y/N): ").strip().lower() == "y":
                _run_process(cwd, ["docker", "compose", "down"])
        elif choice == "7":
            svc = input("서비스 이름 [기본 app]: ").strip() or "app"
            shell = input("쉘 [기본 sh]: ").strip() or "sh"
            _run_process(cwd, ["docker", "compose", "exec", "-it", svc, shell])
        else:
            console.print("[yellow]잘못된 번호입니다.[/yellow]")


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
        else:
            console.print("[yellow]잘못된 번호입니다.[/yellow]")


@cli.command()
def menu():
    """번호로 환경 확인 / Docker Compose / Git 명령을 실행합니다. (프로젝트 디렉토리에서 실행)"""
    cwd = _project_root()
    console.print(f"[bold]dogi menu[/bold]  작업 경로: [cyan]{cwd}[/cyan]")

    while True:
        console.print("\n[bold]── 메인 메뉴 ──[/bold]")
        console.print("  1) 프로젝트 환경 확인")
        console.print("  2) Docker Compose")
        console.print("  3) Git")
        console.print("  4) DOGI_COMMANDS.txt 다시 생성 (dogi scan)")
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
            ctx = click.get_current_context()
            ctx.invoke(scan)
        else:
            console.print("[yellow]잘못된 번호입니다.[/yellow]")


if __name__ == "__main__":
    cli()
