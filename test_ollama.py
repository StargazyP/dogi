import requests


def test_ollama():
    res = requests.post(
        "http://localhost:11434/api/generate",
        json={
            "model": "codellama",
            "prompt": "say hello",
            "stream": False,
        },
        timeout=60,
    )
    res.raise_for_status()
    print(res.json()["response"])


if __name__ == "__main__":
    test_ollama()
