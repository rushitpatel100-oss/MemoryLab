"""Local-only, typed Ollama transport for application and benchmark clients."""
import hashlib
from http.client import HTTPException
import json
import urllib.request
from urllib.error import HTTPError

from runtime_config import OllamaSettings, local_base_url


class RejectRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise HTTPError(req.full_url, code, "Ollama redirects are disabled", headers, fp)


def request_json(url: str, body: dict | None, timeout: float, *, opener=None):
    headers = {"Content-Type": "application/json"}
    request = urllib.request.Request(url,
        data=json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None,
        headers=headers, method="POST" if body is not None else "GET")
    # Historical research wrappers retain their patchable transport; configured
    # application clients always use the no-proxy, no-redirect opener below.
    open_url = opener or urllib.request.urlopen
    try:
        with open_url(request, timeout=timeout) as response:
            return json.load(response)
    except HTTPException as exc:
        raise OSError("Ollama returned an incomplete or invalid HTTP response.") from exc


def canonical_tag(tag: str) -> str:
    return tag if ":" in tag.rsplit("/", 1)[-1] else tag + ":latest"


class OllamaClient:
    def __init__(self, settings: OllamaSettings = OllamaSettings(), *, opener=None):
        self.settings = settings
        self.base_url = local_base_url(settings.base_url)
        self.opener = opener or urllib.request.build_opener(
            urllib.request.ProxyHandler({}), RejectRedirects()).open

    def chat(self, body: dict):
        return request_json(self.base_url + "/api/chat", body,
                            self.settings.chat_timeout, opener=self.opener)

    def embed(self, sentences: list[str]):
        return request_json(self.base_url + "/api/embed",
                            {"model": self.settings.embedding_model, "input": sentences},
                            self.settings.embedding_timeout, opener=self.opener)

    def model_tags(self):
        result = request_json(self.base_url + "/api/tags", None, 6, opener=self.opener)
        if not isinstance(result, dict) or not isinstance(result.get("models"), list):
            raise ValueError("Ollama returned an invalid model list.")
        return [m for m in result["models"] if isinstance(m, dict) and isinstance(m.get("name"), str)]

    def embedding_fingerprint(self) -> str:
        wanted = canonical_tag(self.settings.embedding_model)
        for item in self.model_tags():
            if canonical_tag(item["name"]) == wanted:
                digest = item.get("digest")
                if not isinstance(digest, str) or not digest.strip():
                    raise ValueError("Embedding model digest unavailable; cannot use a stale vector cache.")
                identity = json.dumps([self.base_url, wanted, digest, "topic-fact-v1"])
                return hashlib.sha256(identity.encode()).hexdigest()
        raise ValueError(f"Embedding model {wanted} is not installed locally.")
