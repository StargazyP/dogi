# dogi 프로젝트 아키텍처

`dogi`는 터미널 명령을 통해 Ollama 모델을 호출하고, 추후 배포 자동화(`deploy`)로 확장 가능한 Python CLI 프로젝트입니다.

## 전체 흐름

```mermaid
flowchart LR
    U[사용자 터미널<br/>dogi run / dogi deploy] --> C[CLI 엔트리포인트<br/>dogi/cli.py<br/>Click]

    C --> A[Ollama API 호출<br/>POST /api/generate<br/>localhost:11434]
    C --> D[향후 자동화 파이프라인<br/>git pull / docker build / compose up]

    A --> R[응답 출력<br/>rich 콘솔 로그]
    C --> T[테스트/검증<br/>test_ollama.py / pytest]
    A --> T

    S[프로젝트 설정/의존성<br/>pyproject.toml / requirements.txt / venv / README.md] -.지원.-> C
```

## 디렉토리 구조

```text
dogi/
├── dogi/
│   ├── __init__.py
│   └── cli.py                # dogi CLI 명령(run, deploy)
├── tests/                    # pytest 테스트 디렉토리
├── test_ollama.py            # Ollama 연결 단독 테스트
├── pyproject.toml            # 패키지 메타/스크립트(dogi)
├── requirements.txt          # 런타임 + 테스트 의존성
├── docker-compose.yml        # 컨테이너 실행 템플릿
└── README.md                 # 실행/설치 가이드
```

## 런타임 시퀀스 (`dogi run`)

1. 사용자가 `dogi run` 실행
2. Click이 `dogi.cli:cli` 엔트리포인트에서 `run` 커맨드 라우팅
3. `requests.post()`로 Ollama `POST /api/generate` 호출
4. 모델 응답(JSON) 파싱 후 콘솔에 출력
5. 실패 시 예외 메시지 출력 후 종료 코드 1 반환

## 확장 포인트

- `deploy` 명령에 Git/Docker 자동화 단계 추가
- `.godo.yml` 또는 `.dogi.yml` 같은 YAML 설정 파일 도입
- 모델 fallback(예: codellama 미존재 시 qwen2 자동 전환)
- `pytest` 기반 CLI 통합 테스트 강화
