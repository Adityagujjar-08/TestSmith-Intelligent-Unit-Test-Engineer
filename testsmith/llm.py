"""LLM access with a reproducible response cache.

Providers
---------
``anthropic``  Claude via the Anthropic API (``ANTHROPIC_API_KEY``).
``openai``     Any OpenAI-compatible chat model (``OPENAI_API_KEY``, optional ``OPENAI_BASE_URL``).
``replay``     No network: answer only from the cache. Used for CI, grading and
               exact reproduction of reported numbers.

Every real call is stored in ``llm_cache/<prompt-sha>__<model>.json`` with the
full prompt, response, model, temperature and token usage, so any experiment
can be replayed bit-for-bit. Keys are never written to the cache.

Recording a response produced outside the API (e.g. in a chat UI):
    python -m testsmith.llm store --prompt-file p.txt --response-file r.txt \
        --model <model-name> --note "how it was produced"
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

DEFAULT_CACHE = Path(os.environ.get("TESTSMITH_LLM_CACHE", Path(__file__).resolve().parent.parent / "llm_cache"))
DEFAULT_MODELS = {"anthropic": "claude-sonnet-5-5", "openai": "gpt-4o-mini", "replay": "any"}


class CacheMiss(RuntimeError):
    pass


def prompt_key(prompt: str) -> str:
    return hashlib.sha256(prompt.encode("utf-8")).hexdigest()[:16]


def _safe(model: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]", "_", model)


@dataclass
class LLMResponse:
    text: str
    cached: bool
    model: str
    input_tokens: int = 0
    output_tokens: int = 0


@dataclass
class LLM:
    provider: str = "replay"
    model: str | None = None
    temperature: float = 0.0
    max_tokens: int = 8000
    cache_dir: Path = DEFAULT_CACHE
    calls: list[dict] = field(default_factory=list)

    def __post_init__(self) -> None:
        if self.provider not in DEFAULT_MODELS:
            raise ValueError(f"unknown provider {self.provider!r}")
        self.model = self.model or os.environ.get("TESTSMITH_MODEL") or DEFAULT_MODELS[self.provider]
        self.cache_dir = Path(self.cache_dir)

    # ------------------------------------------------------------------ cache
    def _lookup(self, prompt: str) -> dict | None:
        key = prompt_key(prompt)
        exact = self.cache_dir / f"{key}__{_safe(self.model)}.json"
        if exact.exists():
            return json.loads(exact.read_text(encoding="utf-8"))
        if self.provider == "replay":
            for path in sorted(self.cache_dir.glob(f"{key}__*.json")):
                return json.loads(path.read_text(encoding="utf-8"))
        return None

    def complete(self, prompt: str, purpose: str = "") -> LLMResponse:
        hit = self._lookup(prompt)
        if hit is not None:
            resp = LLMResponse(hit["response"], True, hit["model"],
                               hit.get("usage", {}).get("input_tokens", 0),
                               hit.get("usage", {}).get("output_tokens", 0))
        elif self.provider == "replay":
            raise CacheMiss(
                f"No cached response for prompt {prompt_key(prompt)} ({purpose}). Run with "
                "--provider anthropic/openai and an API key, or record one with "
                "`python -m testsmith.llm store`.")
        else:
            resp = self._call(prompt)
            store(prompt, resp.text, model=resp.model, provider=self.provider,
                  temperature=self.temperature, cache_dir=self.cache_dir,
                  usage={"input_tokens": resp.input_tokens, "output_tokens": resp.output_tokens},
                  note=purpose)
        self.calls.append({"purpose": purpose, "prompt_key": prompt_key(prompt), "cached": resp.cached,
                           "model": resp.model, "input_tokens": resp.input_tokens,
                           "output_tokens": resp.output_tokens})
        return resp

    def _call(self, prompt: str) -> LLMResponse:
        if self.provider == "anthropic":
            import anthropic  # pip install testsmith[llm]
            client = anthropic.Anthropic()
            msg = client.messages.create(model=self.model, max_tokens=self.max_tokens,
                                         temperature=self.temperature,
                                         messages=[{"role": "user", "content": prompt}])
            text = "".join(getattr(b, "text", "") for b in msg.content)
            return LLMResponse(text, False, self.model, msg.usage.input_tokens, msg.usage.output_tokens)
        import openai
        client = openai.OpenAI()
        out = client.chat.completions.create(model=self.model, temperature=self.temperature,
                                             max_tokens=self.max_tokens,
                                             messages=[{"role": "user", "content": prompt}])
        usage = out.usage
        return LLMResponse(out.choices[0].message.content or "", False, self.model,
                           getattr(usage, "prompt_tokens", 0), getattr(usage, "completion_tokens", 0))

    def usage(self) -> dict:
        return {"calls": len(self.calls), "cached_calls": sum(c["cached"] for c in self.calls),
                "input_tokens": sum(c["input_tokens"] for c in self.calls),
                "output_tokens": sum(c["output_tokens"] for c in self.calls)}


def store(prompt: str, response: str, *, model: str, provider: str, temperature: float = 0.0,
          cache_dir: Path = DEFAULT_CACHE, usage: dict | None = None, note: str = "") -> Path:
    cache_dir = Path(cache_dir)
    cache_dir.mkdir(parents=True, exist_ok=True)
    path = cache_dir / f"{prompt_key(prompt)}__{_safe(model)}.json"
    record = {"prompt_key": prompt_key(prompt), "provider": provider, "model": model,
              "temperature": temperature, "created": datetime.now(timezone.utc).isoformat(),
              "usage": usage or {}, "note": note, "prompt": prompt, "response": response}
    path.write_text(json.dumps(record, indent=2, ensure_ascii=False), encoding="utf-8")
    return path


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Manage the LLM response cache.")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("store", help="record a response for a prompt")
    s.add_argument("--prompt-file", type=Path, required=True)
    s.add_argument("--response-file", type=Path, required=True)
    s.add_argument("--model", required=True)
    s.add_argument("--provider", default="manual")
    s.add_argument("--note", default="")
    sub.add_parser("list", help="list cached responses")
    args = p.parse_args(argv)
    if args.cmd == "store":
        path = store(args.prompt_file.read_text(encoding="utf-8"),
                     args.response_file.read_text(encoding="utf-8"),
                     model=args.model, provider=args.provider, note=args.note)
        print(path)
    else:
        for path in sorted(DEFAULT_CACHE.glob("*.json")):
            rec = json.loads(path.read_text(encoding="utf-8"))
            print(f"{path.name:<60} {rec['provider']:<10} {rec.get('note', '')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
