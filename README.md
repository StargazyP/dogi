# dogi

Ollama 기반 CLI 자동화 프로젝트 초기 템플릿입니다.

## 1) 기본 환경
- Python 3.10+
- Git
- Docker + Docker Compose
- Linux / WSL2 권장

## 2) Ollama 설치
```bash
curl -fsSL https://ollama.com/install.sh | sh
ollama pull codellama
ollama pull llama3
ollama run codellama
```

## 3) 로컬 실행
```bash
cd /home/jangdonggun/포트폴리오/dogi
python3 -m venv venv
source venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt
pip install -e .
dogi run

# codellama 사용 시(초기 로딩이 오래 걸릴 수 있음)
dogi run --model codellama --timeout 300
```

## 4) Ollama 연결 테스트
```bash
python test_ollama.py
```

## 5) 프로젝트 스캔 및 명령 템플릿 생성
```bash
dogi scan
```

생성된 `DOGI_COMMANDS.txt`에는 다음 템플릿이 포함됩니다.
- Docker Compose 빌드/실행/로그/exec
- Dockerfile 기반 단독 실행
- Git push/merge 흐름 템플릿

## 6) 번호 메뉴로 환경 확인 / Docker / Git 실행
프로젝트 루트로 이동한 뒤:
```bash
dogi menu
```
메인에서 `1` 환경 확인, `2` Docker Compose 하위 메뉴, `3` Git 하위 메뉴, `4` `dogi scan`과 동일하게 `DOGI_COMMANDS.txt` 재생성.
