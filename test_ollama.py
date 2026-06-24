"""Ollama 선택 기능 연결 테스트. Ollama 미설치 시 실패해도 deploy/menu는 정상."""

import os
import sys

import requests


def _ollama_base_url() -> str:
    for key in ("OLLAMA_BASE_URL", "OLLAMA_HOST", "OLLAMA_URL"):
        value = os.environ.get(key, "").strip()
        if value:
            return value.rstrip("/")
    return "http://localhost:11434"


def test_ollama():
    base_url = _ollama_base_url()
    print(f"Ollama endpoint: {base_url}")
    print("(선택 기능 — Ollama 없어도 dogi deploy / dogi menu 사용 가능)")
    res = requests.post(
        f"{base_url}/api/generate",
        json={
            "model": os.environ.get("DOGI_OLLAMA_MODEL", "qwen2:1.5b"),
            "prompt": "say hello",
            "stream": False,
        },
        timeout=60,
    )
    res.raise_for_status()
    print(res.json()["response"])


if __name__ == "__main__":
    try:
        test_ollama()
    except requests.RequestException as exc:
        print(f"Ollama 연결 실패: {exc}", file=sys.stderr)
        print("dogi deploy / dogi menu 는 Ollama 없이 사용할 수 있습니다.", file=sys.stderr)
        sys.exit(1)
