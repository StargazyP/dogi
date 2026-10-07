# dogi 통합 문서

> dogi 프로젝트의 **단일 참고 문서**입니다.  
> (기존 `README.md`, `ARCHITECTURE.md`, `GITHUB_사용가이드.md`, `DEVELOPMENT_GUIDELINES.md`, `RUNBOOK.md`, `RELEASE_ROLLBACK_GUIDE.md`, `COMPLETION_CHECKLIST.md`, `TOOL_TUTORIAL_KO.md` 내용 통합)

---

## 목차

1. [Ollama 연동 검토 (결론)](#1-ollama-연동-검토-결론)
2. [dogi 개요](#2-dogi-개요)
3. [아키텍처](#3-아키텍처)
4. [설치 및 환경](#4-설치-및-환경)
5. [CLI 명령어](#5-cli-명령어)
6. [GitHub · Git 연동](#6-github--git-연동)
7. [운영 · 배포 · 롤백](#7-운영--배포--롤백)
8. [개발 가이드 · 테스트 · CI](#8-개발-가이드--테스트--ci)
9. [문제 해결](#9-문제-해결)
10. [튜토리얼 · 확장 로드맵](#10-튜토리얼--확장-로드맵)

---

9. [문제 해결](#9-문제-해결)
10. [튜토리얼 · 확장 로드맵](#10-튜토리얼--확장-로드맵)
11. [GitHub 오픈소스 배포 · 사용자 시나리오](#11-github-오픈소스-배포--사용자-시나리오)

---

## 1. Ollama 연동 (Optional — 구현 반영)

### 1.1 기능별 Ollama 의존성

| 기능 | Ollama | 기본 동작 |
|------|--------|-----------|
| `dogi deploy` | **불필요** | Git + Docker만 |
| `dogi menu` | **불필요** | Docker / Git 대화형 |
| `dogi scan` | **기본 불필요** | 규칙 기반 힌트 (`package.json`→node 등) |
| `dogi scan --use-llm` | **선택** | Ollama 힌트 시도 → 실패 시 규칙 fallback |
| `dogi run` | **필요** | Ollama 연결·데모 전용 (deploy와 무관) |

### 1.2 설계 원칙

- **핵심 경로(deploy/menu/scan 기본)는 Ollama 없이 100% 동작**
- Ollama 실패 시 deploy/menu/scan에 영향 없음
- `dogi run` 실패 시 “Ollama는 선택, deploy/menu는 가능” 안내 출력
- LLM 응답은 sanitize 후 참고용만 — **자동 셸 실행 없음**

### 1.3 Ollama 사용 시 (선택)

```bash
# 연결 테스트 (선택)
ollama pull qwen2:1.5b
dogi run

# scan에 LLM 힌트 적용 (선택)
dogi scan --use-llm

export OLLAMA_BASE_URL=http://192.168.0.10:11434
python test_ollama.py
```

**한 줄 요약:** clone 후 **Python + Git + Docker만** 설치하면 `deploy` / `menu` / `scan`을 바로 쓸 수 있습니다.

---

## 2. dogi 개요

**dogi**는 로컬 프로젝트에서 Docker Compose 배포, Git/GitHub 작업, (선택) Ollama 보조를 터미널에서 수행하는 **Python CLI**입니다.

### 제공 명령

| 명령 | 용도 |
|------|------|
| `dogi run` | Ollama 연결·간단 생성 테스트 (선택) |
| `dogi scan` | 프로젝트 스캔 → `DOGI_COMMANDS.txt`, `.dogi_scan.json` |
| `dogi menu` | 번호 메뉴: 환경 / Docker / Git / scan / GitHub 업로드 |
| `dogi deploy` | git pull 사전검사 → pull → compose build → up → 상태 확인 |

### 사전 요구사항

| 항목 | deploy/menu | run/scan LLM |
|------|-------------|--------------|
| Python 3.10+ | 필수 | 필수 |
| Git | deploy·menu Git | scan 템플릿 |
| Docker + Compose | deploy·menu Docker | — |
| Ollama | **불필요** | `run` 또는 `scan --use-llm`만 |
| OS | Linux / WSL2 권장 | 동일 |

### 디렉터리 구조

```text
dogi/
├── dogi/
│   ├── __init__.py
│   └── cli.py              # CLI 전체 (run, scan, menu, deploy)
├── tests/
│   └── test_deploy.py      # deploy 단위 테스트
├── test_ollama.py          # Ollama 연결 단독 스크립트
├── pyproject.toml
├── requirements.txt
├── docker-compose.yml      # dogi 자체 개발용 compose
└── DOGI.md                 # 이 문서
```

---

## 3. 아키텍처

```mermaid
flowchart TB
    U[사용자] --> CLI[dogi/cli.py Click]

    CLI --> RUN[dogi run]
    CLI --> SCAN[dogi scan]
    CLI --> MENU[dogi menu]
    CLI --> DEPLOY[dogi deploy]

    RUN --> OLLAMA[Ollama API optional]
    SCAN --> OLLAMA
    SCAN --> RULES[규칙 fallback]

    MENU --> DOCKER[docker compose]
    MENU --> GIT[git / GitHub wizard]

    DEPLOY --> PRECHECK[git ls-remote 사전검사]
    PRECHECK --> PULL[git pull]
    PULL --> BUILD[docker compose build]
    BUILD --> UP[docker compose up -d]
    UP --> HC[ps + logs]
```

### `dogi deploy` 시퀀스

1. compose/project 경로 해석 (`--preset portfolio`, `--project-dir`, `-f`)
2. **GitHub pull 사전 검사** (`git ls-remote origin <branch>`)
3. `git pull origin <branch>` (또는 `--skip-git-pull`)
4. `docker compose build` (또는 `--skip-build`)
5. `docker compose up -d`
6. `docker compose ps` + `logs --tail=50 <service>` (또는 `--skip-healthcheck`)

### 확장 포인트

- `.dogi.yml` 프로젝트별 설정
- `dogi doctor` 환경 진단
- scan `--no-llm`, deploy 서비스별 build
- 모델 fallback (codellama → qwen2)

---

## 4. 설치 및 환경

### 4.1 clone · venv · 설치

```bash
git clone <저장소_URL>
cd dogi

python3 -m venv venv
source venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt
pip install -e .

dogi --help
```

### 4.2 Ollama (선택 — `dogi run` / `scan --use-llm`만)

```bash
curl -fsSL https://ollama.com/install.sh | sh
ollama pull qwen2:1.5b

# 원격 Ollama
export OLLAMA_BASE_URL=http://192.168.0.10:11434
dogi run
```

빠른 연결 테스트:

```bash
python test_ollama.py   # 또는 dogi run
```

### 4.3 환경 변수

```bash
export OLLAMA_BASE_URL=http://localhost:11434
export DOGI_PORTFOLIO_DIR=/home/jangdonggun/포트폴리오/portfolio
export DOGI_PROJECT_DIR=/path/to/project
export DOGI_COMPOSE=/path/to/docker-compose.yml
```

### 4.4 dogi 자체 Docker Compose

```bash
docker compose up      # 컨테이너 안에서 venv + dogi run
docker compose down
```

---

## 5. CLI 명령어

### 5.1 `dogi run` (Ollama, 선택)

```bash
dogi run
dogi run --model codellama --prompt "say hello" --timeout 300
```

- `POST /api/generate`, 기본 모델 `qwen2:1.5b`
- 실패 시 exit 1

### 5.2 `dogi scan`

```bash
dogi scan              # 규칙 기반 (Ollama 불필요, 기본)
dogi scan --use-llm    # Ollama 힌트 시도 (선택)
```

- Git / compose / Dockerfile / package.json / pyproject.toml 등 존재 여부 스캔
- **기본:** 규칙 기반 런타임 힌트 (네트워크·Ollama 호출 없음)
- **`--use-llm`:** Ollama 힌트 시도 → 실패 시 규칙 fallback
- 생성: `DOGI_COMMANDS.txt`, `.dogi_scan.json`

### 5.3 `dogi menu`

```bash
dogi menu
```

| 번호 | 기능 |
|------|------|
| 1 | 환경 확인 (pwd, python, git, docker 버전) |
| 2 | Docker Compose (config/build/up/ps/logs/down/exec, compose 자동 생성) |
| 3 | Git (status, pull, commit, push, merge, remote, git init) |
| 4 | scan과 동일 (`DOGI_COMMANDS.txt` 재생성) |
| 5 | GitHub 업로드 (origin 없·upstream 없을 때만) |
| 0 | 종료 |

### 5.4 `dogi deploy`

**기본:**

```bash
dogi deploy
```

**portfolio 스택:**

```bash
dogi deploy --preset portfolio --skip-git-pull --dry-run

cd /home/jangdonggun/포트폴리오/portfolio
dogi deploy --skip-git-pull --service nginx
dogi deploy --skip-git-pull --service spring --skip-build
```

**주요 옵션:**

```bash
dogi deploy --branch develop
dogi deploy -f ./custom-compose.yml --project-dir ./stack
dogi deploy --service nginx --service spring
dogi deploy --skip-git-pull --skip-build --skip-healthcheck
dogi deploy --dry-run
dogi deploy --log-file artifacts/deploy.log
```

**서비스 자동 선택:**
- compose에 `app` 있으면 `app`
- 없으면 첫 서비스 (portfolio는 `--preset` 시 `nginx`)

**GitHub pull 사전 검사:**
- `git ls-remote origin <branch>` 로 인증·브랜치 확인
- 실패 시 PAT/SSH 안내 후 exit 1
- pull 생략: `--skip-git-pull`

**로그:** `logs/deploy_YYYYMMDD_HHMMSS.log` (또는 `--log-file`)

---

## 6. GitHub · Git 연동

### 6.1 deploy의 Git

- dogi가 토큰을 저장·주입하지 **않음**
- 기존 Git/`gh auth`/SSH 설정을 그대로 사용
- 사전 검사 실패 시 HTTPS → PAT·`gh auth login`, SSH → 키 등록 안내

### 6.2 menu Git / GitHub 업로드

표준 첫 업로드:

```bash
git init
git add .
git commit -m "chore: initial commit"
git branch -M main
git remote add origin https://github.com/USER/REPO.git
git push -u origin main
```

menu **5) GitHub 업로드**: URL 입력 → origin 설정 → `push -u origin main`

---

## 7. 운영 · 배포 · 롤백

### 7.1 RUNBOOK — 표준 배포

**사전 점검:**
- 프로젝트/compose 경로 확인
- Docker daemon 동작
- (pull 사용 시) Git origin·인증

**DRY-RUN:**

```bash
dogi deploy --branch main --service app --dry-run
# portfolio: dogi deploy --preset portfolio --dry-run --skip-git-pull
```

**실제 배포:**

```bash
dogi deploy --branch main --service app
```

**장애 대응:**

| 단계 | 확인 |
|------|------|
| pull 사전검사/pull | origin, PAT/SSH, 브랜치명, 충돌 |
| build | Dockerfile, 네트워크, 레지스트리 |
| up | 포트 충돌, 볼륨 권한 |
| 헬스체크 | `docker compose ps`, `logs --tail=200` |

### 7.2 릴리즈 · 롤백

**릴리즈:**
1. `main` 동기화
2. `pytest -q tests` 통과
3. `dogi deploy --dry-run`
4. `dogi deploy --branch main --service <서비스>`
5. ps + logs 확인

**롤백:**

```bash
git checkout <last-good-commit>
dogi deploy --branch main --service app --skip-git-pull
```

- DB 마이그레이션 호환성 먼저 확인
- 롤백도 deploy 로그 보관

---

## 8. 개발 가이드 · 테스트 · CI

### 8.1 개발 원칙

- MVP 단위, 명시적 실패(exit 1 + 메시지)
- Ollama/Docker는 테스트에서 mock
- `dogi run` / `scan` / `menu` UX 하위 호환
- deploy 파이프라인: `pull → build → up → healthcheck`
- 파괴적 명령(`down`, `prune`)은 deploy 기본에 넣지 않음

### 8.2 테스트

```bash
source venv/bin/activate
pytest -q tests
python -m compileall dogi tests
```

- `CliRunner` + `monkeypatch`로 git/docker mock
- deploy: 성공 / 사전조건 실패 / skip 옵션 / pull 사전검사 등

### 8.3 CI (GitHub Actions)

- push/PR 시 `pytest -q tests`, compileall

### 8.4 완료 체크리스트 (현재)

- [x] deploy `--dry-run`, `--log-file`, 브랜치·서비스 검증
- [x] deploy 테스트 20개+
- [x] GitHub Actions
- [x] RUNBOOK / 릴리즈·롤백 가이드
- [x] portfolio preset, pull 사전검사
- [ ] scan `--no-llm`, test_ollama.py env 통일 (권장)

---

## 9. 문제 해결

| 증상 | 확인 |
|------|------|
| `dogi run` 실패 | **deploy/menu와 무관** — Ollama 선택 기능. 미사용 시 무시 가능 |
| scan 기본 동작 | **규칙 기반** — Ollama 없이 정상. LLM 원하면 `--use-llm` |
| deploy pull 사전검사 실패 | Git 저장소, origin, PAT/SSH, 브랜치 |
| compose 없음 | `docker-compose.yml` / `compose.yml` 또는 `--preset portfolio` |
| portfolio deploy 서비스 오류 | `--service nginx` 등 실제 서비스명 지정 |
| deploy without Ollama | **Ollama 불필요** — `--skip-git-pull`만 필요할 수 있음 |

---

## 10. 튜토리얼 · 확장 로드맵

### 10.1 처음 만들 때 권장 순서

1. Click CLI 뼈대 (`run`, `scan`, `menu`)
2. 파일 시스템 스캔 + JSON 캐시
3. Docker menu (확인 질문 포함)
4. Git / GitHub wizard
5. Ollama 보조 (fallback 필수)
6. `deploy` + pytest + CI

### 10.2 실사용 우선순위

1. `deploy` 안정성 (pull 검사, portfolio preset) ✅
2. `menu` Docker/Git 안정성 ✅
3. `scan` 템플릿 정확도
4. Ollama — 선택 기능으로 유지
5. `.dogi.yml`, `dogi doctor`

### 10.3 보안

- AI 응답을 셸에 직접 실행하지 않음 (sanitize)
- `docker compose down` 등은 확인 후 실행
- `.env`·토큰 커밋 금지

---

## 11. GitHub 오픈소스 배포 · 사용자 시나리오

GitHub에 공개했을 때, **외부 사용자**가 dogi를 어떻게 쓰게 되는지 정리합니다.

### 11.1 저장소 공개 전 체크 (Maintainer)

| 항목 | 상태 |
|------|------|
| `LICENSE` (MIT) | 포함 |
| `README.md` | 빠른 시작 + DOGI.md 링크 |
| `DOGI.md` | 통합 문서 |
| CI (`.github/workflows/ci.yml`) | push/PR 시 pytest |
| Ollama | **필수 아님** — CI에 Ollama 없음 |
| 비밀정보 | `.env`, PAT, 개인 경로 하드코딩 없음 |

### 11.2 시나리오 A — “배포만 쓰는” 사용자 (가장 일반)

**페르소나:** 다른 프로젝트를 Docker Compose로 운영하는 개발자. Ollama 관심 없음.

```bash
git clone https://github.com/<USER>/dogi.git
cd dogi
python3 -m venv venv && source venv/bin/activate
pip install -r requirements.txt && pip install -e .

cd /path/to/my-app          # 자신의 compose 프로젝트
dogi deploy --dry-run --skip-git-pull
dogi deploy --skip-git-pull --service web
```

**흐름:**
1. clone → pip install (Ollama 단계 **생략**)
2. 자신의 프로젝트 디렉터리에서 `dogi deploy`
3. pull 쓰려면 GitHub PAT/SSH 미리 설정 → deploy 시작 시 **pull 사전검사** 통과 후 진행

### 11.3 시나리오 B — “메뉴로 Git·Docker” 초보 사용자

**페르소나:** CLI보다 번호 메뉴를 선호, GitHub 첫 업로드 필요.

```bash
pip install -e .             # dogi 설치만
cd ~/my-new-project
dogi menu
# 4) scan → DOGI_COMMANDS.txt 템플릿
# 3) Git → git init, commit
# 5) GitHub 업로드 → URL 입력 → push
# 2) Docker → compose build / up
```

**흐름:** Ollama 없이 scan(규칙) → menu로 Git/Docker 단계별 진행.

### 11.4 시나리오 C — “기여자(Contributor)”

```bash
git fork → clone → branch
pip install -e .
pytest -q tests              # Ollama mock, CI와 동일
# PR → GitHub Actions green → merge
```

**흐름:** 테스트는 전부 mock — **Ollama 설치 불필요**.

### 11.5 시나리오 D — “Ollama 데모” 사용자 (선택)

**페르소나:** README의 AI 기능을 체험하고 싶은 사용자.

```bash
ollama pull qwen2:1.5b
dogi run
dogi scan --use-llm
```

**흐름:** Ollama는 **명시적으로 켠 경우만** 사용. 실패해도 deploy/menu 영향 없음.

### 11.6 시나리오 E — “서버 운영자”

**페르소나:** VPS에서 portfolio 등 compose 스택 배포.

```bash
# 서버에 dogi 설치 (Ollama 없음)
export DOGI_PORTFOLIO_DIR=/opt/portfolio
dogi deploy --preset portfolio --skip-git-pull --service nginx --dry-run
dogi deploy --preset portfolio --skip-git-pull
```

**흐름:**
- 서버에는 Git pull 대신 `--skip-git-pull` + CI/CD가 코드 배포하는 패턴 흔함
- pull 쓸 경우 `git ls-remote` 사전검사 → PAT/SSH 필요

### 11.7 오픈소스 README에 보일 이상적인 첫 화면

```text
dogi — Docker/Git CLI for local deploy

필수: Python 3.10+, Git, Docker Compose
선택: Ollama (dogi run, scan --use-llm)

pip install -e .
dogi deploy --help
```

### 11.8 최종 검토 결론 (오픈소스 관점)

| 질문 | 답 |
|------|-----|
| Ollama 없이 clone 후 바로 쓸 수 있나? | **예** — deploy, menu, scan(기본) |
| CI가 Ollama에 의존하나? | **아니오** |
| 신규 사용자 진입 장벽 | Python + Docker + Git (일반적 DevOps 스택) |
| 포지셔닝 | “로컬 LLM CLI”보다 **“Docker/Git 배포 CLI (+선택 AI)”** 가 적합 |
| 공개 시 강조할 명령 | `dogi deploy`, `dogi menu` |
| 선택 기능 | `dogi run`, `dogi scan --use-llm` |

---

*문서 갱신: 2026-05-27 · dogi v0.1.0 · Ollama optional 반영*
