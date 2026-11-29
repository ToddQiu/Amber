"""Model endpoints used by every remote analysis workflow."""
import hashlib
import json
import os
import re
from dataclasses import dataclass
from types import SimpleNamespace
from urllib.parse import quote, urlsplit


@dataclass(frozen=True)
class Provider:
    label: str
    url: str
    model: str
    env: str = ""


PROVIDERS = {
    "openai": Provider("OpenAI", "https://api.openai.com/v1", "gpt-5-mini", "OPENAI_API_KEY"),
    "zhipu": Provider("智谱 GLM", "https://open.bigmodel.cn/api/paas/v4", "glm-5.3", "ZAI_API_KEY"),
    "deepseek": Provider("DeepSeek", "https://api.deepseek.com", "deepseek-flash", "DEEPSEEK_API_KEY"),
    "qwen": Provider("阿里云百炼（北京）", "https://dashscope.aliyuncs.com/compatible-mode/v1", "qwen-plus", "DASHSCOPE_API_KEY"),
    "gemini": Provider("Google Gemini", "https://generativelanguage.googleapis.com/v1beta/openai", "gemini-4-hydrogen", "GEMINI_API_KEY"),
    "anthropic": Provider("Anthropic Claude", "https://api.anthropic.com/v1", "claude-sonnet-4-6", "ANTHROPIC_API_KEY"),
    "custom": Provider("自定义（Chat Completions 兼容）", "", ""),
    "custom-responses": Provider("自定义（Responses API）", "", ""),
    "custom-messages": Provider("自定义（Anthropic Messages）", "", ""),
    "custom-gemini": Provider("自定义（Gemini generateContent）", "", ""),
}


def model_settings(values):
    provider = values.get("provider", "openai")
    if not isinstance(provider, str) or provider not in PROVIDERS:
        raise ValueError("请选择有效的模型服务商")
    preset = PROVIDERS[provider]
    model = values.get("model", preset.model)
    if not isinstance(model, str) or not re.fullmatch(r"[^\s\x00-\x1f\x7f]{1,256}", model):
        raise ValueError("请填写服务商提供的模型 ID")
    url = preset.url
    if not preset.url:
        url = values.get("base_url", "")
        if not isinstance(url, str) or len(url) > 2048 or re.search(r"[\s\\\x00-\x1f\x7f?#]", url):
            raise ValueError("请填写有效的 API Base URL")
        url = url.rstrip("/")
        parts = urlsplit(url)
        try:
            parts.port
        except ValueError:
            raise ValueError("API Base URL 的端口无效") from None
        if (not parts.hostname or parts.username is not None or parts.password is not None
                or not (parts.scheme == "https" or parts.scheme == "http" and parts.hostname in {"localhost", "127.0.0.1", "::1"})):
            raise ValueError("API Base URL 须使用 HTTPS，本机服务也可使用 HTTP")
        if parts.path.endswith(("/chat/completions", "/responses", "/messages", ":generateContent")):
            raise ValueError("请填写 Base URL，去掉末尾的具体接口路径")
    elif values.get("base_url") not in (None, "", url):
        raise ValueError("第三方地址请使用自定义服务商")
    return {"provider": provider, "model": model, "base_url": url}


def credential_scope(provider, base_url):
    if not PROVIDERS[provider].url:
        return provider + "-" + hashlib.sha256(base_url.encode()).hexdigest()
    return provider


def environment_key(provider):
    return os.environ.get(PROVIDERS[provider].env, "").strip() if PROVIDERS[provider].env else ""


def configured_key(config):
    # A resolved workspace with no key must stay keyless, including background jobs.
    if isinstance(config, dict):
        if "api_key" in config:
            return config["api_key"]
        return environment_key(config.get("provider", "openai"))
    if hasattr(config, "api_key"):
        return config.api_key
    return environment_key(getattr(config, "provider", "openai"))


def schema_prompt(schema):
    return "\n只返回符合以下 JSON Schema 的 JSON 对象。\n" + json.dumps(schema, ensure_ascii=False)


def validated_output(content, schema, model, response_id):
    import fastjsonschema
    content = (content or "").strip()
    fenced = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", content, re.S | re.I)
    if fenced:
        content = fenced[1]
    try:
        fastjsonschema.validate(schema, json.loads(content), use_default=False)
    except (ValueError, fastjsonschema.JsonSchemaException):
        raise ValueError("模型返回的分析格式未通过校验") from None
    return SimpleNamespace(output_text=content, status="completed", model=model, id=response_id)


class ProviderResponses:
    def __init__(self, provider, url, key, timeout):
        self.provider = provider
        self.url = url
        self.key = key
        self.timeout = timeout

    def post(self, path, headers, body):
        import httpx
        # Send only this endpoint's headers. SDK environment overrides may contain another service's key.
        try:
            response = httpx.post(self.url + path, headers=headers, json=body, timeout=self.timeout)
        except httpx.TimeoutException:
            raise TimeoutError("模型请求超时") from None
        except httpx.RequestError:
            raise ConnectionError("无法连接模型服务") from None
        if not response.is_success:
            error = RuntimeError("模型服务拒绝请求")
            error.status_code = response.status_code
            raise error
        return response.json()

    def create(self, *, model, input, text, max_output_tokens=None, **options):
        schema = text["format"]["schema"]
        headers = {"Authorization": f"Bearer {self.key}"}
        if self.provider == "custom-responses":
            body = {"model": model, "input": input, "text": text, **options}
            if max_output_tokens is not None:
                body["max_output_tokens"] = max_output_tokens
            data = self.post("/responses", headers, body)
            if data.get("status") != "completed":
                raise ValueError("模型未返回完整分析")
            content = "".join(part["text"] for msg in data.get("output", []) if msg.get("type") == "message"
                              for part in msg.get("content", []) if part.get("type") == "output_text")
            return validated_output(content, schema, data.get("model", model), data.get("id"))

        system = input[0]["content"] + schema_prompt(schema)
        limit = max_output_tokens or 4096
        if self.provider == "custom-messages":
            headers = {"x-api-key": self.key, "anthropic-version": "2023-06-01"}
            data = self.post("/messages", headers, {"model": model, "max_tokens": limit, "system": system, "messages": input[1:]})
            if data.get("stop_reason") != "end_turn":
                raise ValueError("模型未返回完整分析")
            content = "".join(part["text"] for part in data["content"] if part["type"] == "text")
        elif self.provider == "custom-gemini":
            path = "/models/" + quote(model.removeprefix("models/"), safe="") + ":generateContent"
            body = {"systemInstruction": {"parts": [{"text": system}]},
                    "contents": [{"role": "user", "parts": [{"text": m["content"]} for m in input[1:]]}],
                    "generationConfig": {"maxOutputTokens": limit, "responseMimeType": "application/json"}}
            data = self.post(path, {"x-goog-api-key": self.key}, body)
            candidate = next(iter(data.get("candidates", [])), {})
            if candidate.get("finishReason") != "STOP":
                raise ValueError("模型未返回完整分析")
            content = "".join(part.get("text", "") for part in candidate["content"]["parts"] if not part.get("thought"))
            return validated_output(content, schema, data.get("modelVersion", model), data.get("responseId"))
        else:
            messages = [{**input[0], "content": system}, *input[1:]]
            body = {"model": model, "messages": messages, "max_tokens": limit}
            if self.provider in {"deepseek", "zhipu", "qwen", "gemini"}:
                body["response_format"] = {"type": "json_object"}
            if self.provider == "anthropic" and (workspace := os.environ.get("ANTHROPIC_WORKSPACE_ID", "").strip()):
                headers["anthropic-workspace-id"] = workspace
            data = self.post("/chat/completions", headers, body)
            choice = next(iter(data.get("choices", [])), {})
            if choice.get("finish_reason") != "stop":
                raise ValueError("模型未返回完整分析")
            content = choice["message"]["content"]
        return validated_output(content, schema, data.get("model", model), data.get("id"))


def model_client(config, timeout):
    get = config.get if isinstance(config, dict) else lambda key, default=None: getattr(config, key, default)
    provider = get("provider", "openai")
    settings = model_settings({"provider": provider, "base_url": get("base_url"), "model": get("model")})
    key = configured_key(config)
    if not key:
        raise ValueError("请先配置所选服务商的 API Key")
    if provider == "openai":
        from openai import OpenAI
        return OpenAI(api_key=key, base_url=settings["base_url"], timeout=timeout, max_retries=0)
    return SimpleNamespace(responses=ProviderResponses(provider, settings["base_url"], key, timeout))


def test_connection(config, requested):
    if not isinstance(requested, dict) or model_settings(requested) != {
            "provider": config.provider, "model": config.model, "base_url": config.base_url}:
        raise ValueError("所选模型已变更，请先保存设置")
    if not config.api_key:
        raise ValueError("所选服务商尚未配置密钥")
    schema = {"type": "object", "properties": {"ok": {"type": "boolean"}}, "required": ["ok"], "additionalProperties": False}
    try:
        response = model_client(config, 30).responses.create(model=config.model, store=False, max_output_tokens=2048,
            input=[{"role": "system", "content": "Return JSON only."}, {"role": "user", "content": 'Return {"ok":true}.'}],
            text={"format": {"type": "json_schema", "name": "connection_test", "strict": True, "schema": schema}})
        if response.status != "completed" or json.loads(response.output_text).get("ok") is not True:
            raise ValueError("invalid response")
    except Exception as exc:
        status = getattr(exc, "status_code", None)
        if status in (401, 403):
            message = "认证失败，请检查密钥、服务地区和模型权限"
        elif status == 429:
            message = "服务商额度或请求频率受限"
        elif status in (400, 404, 422):
            message = "服务商拒绝请求，请核对 API 地址、模型 ID 和接口兼容性"
        else:
            message = "连接测试未完成，请检查网络以及模型是否支持 JSON 输出"
        raise ValueError(message) from None
