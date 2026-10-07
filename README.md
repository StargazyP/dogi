# dogi

**Docker · Git 배포 CLI** — Ollama는 선택 기능입니다.

[![CI](https://github.com/StargazyP/dogi/actions/workflows/ci.yml/badge.svg)](https://github.com/StargazyP/dogi/actions/workflows/ci.yml)

## 필수 / 선택

| 구분 | 필요 |
|------|------|
| **필수** | Python 3.10+, Git, Docker Compose |
| **선택** | Ollama (`dogi run`, `dogi scan --use-llm`) |

## 빠른 시작 (Ollama 없이)

```bash
git clone https://github.com/StargazyP/dogi.git
cd dogi
python3 -m venv venv && source venv/bin/activate
pip install -r requirements.txt && pip install -e .

dogi deploy --help
dogi menu
dogi scan                    # 규칙 기반, Ollama 불필요
```

## 배포 예시

```bash
cd /path/to/your-project
dogi deploy --dry-run --skip-git-pull
dogi deploy --skip-git-pull --service app
```

## Ollama (선택)

```bash
ollama pull qwen2:1.5b
dogi run
dogi scan --use-llm
```

## 문서

전체 가이드 · 사용자 시나리오 · 운영: **[DOGI.md](DOGI.md)**

## 라이선스

MIT — [LICENSE](LICENSE)
