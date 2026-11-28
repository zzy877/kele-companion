"""大模型客户端：OpenAI 兼容 /chat/completions，支持流式；无 key 时走离线模式。"""

from __future__ import annotations

import json
import random
import ssl
import time
import urllib.error
import urllib.request
from collections.abc import Iterable, Iterator

from .util_time import now

SSL_CTX = ssl.create_default_context()
DEBUG = False          # 由命令行 --debug 打开，会把 HTTP 错误正文打到控制台
LAST_ERROR: str | None = None
RECENT_ISSUES: list[dict] = []       # 最近出过的问题（含已恢复的），仅供排查

# 推理模型的额度下限。
# 为什么需要：deepseek-flash 这类模型会先把额度花在内部思考上，
# 如果 max_tokens 只给 200，第一次几乎必然只产出思考、没有正文，
# 白白浪费一次请求。重试时至少给到这个数，让它能把话说完。
REASONING_RETRY_FLOOR = 1600
# 给短输出留的思考余量（主动消息/她的想法这类"只说一两句"的调用）
REASONING_MIN_BUDGET = 1000


def mask_key(key: str) -> str:
    """只说明"有没有配置、多长"，绝不回显密钥片段。

    密钥一旦被写进日志或接口响应，就等于泄露了，所以这里刻意不显示任何字符。
    """
    if not key:
        return "(未设置)"
    return f"(已配置，长度 {len(key)})"


class LLMError(RuntimeError):
    pass


class EmptyCompletion(LLMError):
    """模型把额度全用在内部思考上，正文一个字都没有。"""


class LLM:
    def __init__(self, config) -> None:
        self.config = config
        llm = config.section("llm")
        self.base_url = (llm.get("base_url") or "").rstrip("/")
        self.api_key = (llm.get("api_key") or "").strip()
        self.model = llm.get("model") or "deepseek-flash"
        self.temperature = float(llm.get("temperature", 0.85))
        self.max_tokens = int(llm.get("max_tokens", 500))
        self.top_p = float(llm.get("top_p", 0.95))
        self.timeout = int(llm.get("timeout", 60))

    # -- 状态 -----------------------------------------------------------
    @property
    def available(self) -> bool:
        return bool(self.base_url and self.api_key)

    def reload(self) -> None:
        self.__init__(self.config)

    def describe(self) -> str:
        if not self.available:
            return "离线模式（未配置 api_key，使用本地规则回复）"
        return f"{self.model} @ {self.base_url}，key {mask_key(self.api_key)}"

    # -- 底层请求 -------------------------------------------------------
    def _endpoint(self, path: str) -> str:
        base = self.base_url
        if not base.endswith("/v1") and "/v1" not in base:
            base = base + "/v1"
        return f"{base}{path}"

    def _request(self, path: str, payload: dict | None, method: str = "POST", stream: bool = False):
        url = self._endpoint(path)
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
            "Accept": "text/event-stream" if stream else "application/json",
            "User-Agent": "ai-girlfriend-prototype/0.1",
        }
        req = urllib.request.Request(url, data=data, method=method, headers=headers)
        return urllib.request.urlopen(req, timeout=self.timeout, context=SSL_CTX)

    # -- 非流式 ---------------------------------------------------------
    def complete(
        self,
        messages: list[dict],
        temperature: float | None = None,
        max_tokens: int | None = None,
        model: str | None = None,
    ) -> str:
        if not self.available:
            raise LLMError("未配置 api_key，无法调用模型")
        budget = int(max_tokens or self.max_tokens)
        # 推理模型会把额度先用在内部思考上，正文可能是空的 —— 自动加倍重试一次
        for attempt in range(2):
            content, reasoning_tokens, finish = self._complete_once(
                messages, temperature, budget, model
            )
            if content:
                # 成功了就把之前的报错清掉。
                # 踩过的坑：重试成功后 LAST_ERROR 一直留着，
                # 网页顶上永远挂一条红字"上次模型调用失败"，
                # 而实际上那次调用**已经自己恢复了** —— 纯属吓人。
                _clear_error()
                if attempt and finish == "length":
                    _remember_error("回复被 max_tokens 截断（思考占用较多）")
                return content
            if not reasoning_tokens:
                return ""
            last = attempt == 1          # 这是最后一次尝试，别再写"已重试"
            _remember_error(
                f"正文为空：思考用了 {reasoning_tokens} tokens（max_tokens={budget}）"
                + ("，重试后仍然没有正文" if last else "，已提高额度重试")
            )
            budget = max(budget * 2, REASONING_RETRY_FLOOR)
        raise EmptyCompletion(f"模型只产出了思考内容，没有正文（max_tokens={budget}）")

    def _complete_once(
        self,
        messages: list[dict],
        temperature: float | None,
        max_tokens: int,
        model: str | None,
    ) -> tuple[str, int, str]:
        payload = {
            "model": model or self.model,
            "messages": messages,
            "temperature": self.temperature if temperature is None else temperature,
            "max_tokens": max_tokens,
            "top_p": self.top_p,
            "stream": False,
        }
        try:
            with self._request("/chat/completions", payload) as resp:
                body = resp.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")[:600]
            _remember_error(f"HTTP {exc.code}: {detail}")
            raise LLMError(f"模型接口返回 HTTP {exc.code}：{detail}") from exc
        except Exception as exc:
            _remember_error(f"{type(exc).__name__}: {exc}")
            raise LLMError(f"无法连接模型接口（{type(exc).__name__}: {exc}）") from exc
        try:
            data = json.loads(body)
            choice = (data.get("choices") or [{}])[0]
            message = choice.get("message") or {}
            content = (message.get("content") or "").strip()
            usage = data.get("usage") or {}
            details = usage.get("completion_tokens_details") or {}
            reasoning_tokens = int(details.get("reasoning_tokens") or 0)
            if not reasoning_tokens and message.get("reasoning_content"):
                reasoning_tokens = 1
            return content, reasoning_tokens, str(choice.get("finish_reason") or "")
        except (json.JSONDecodeError, KeyError, IndexError, TypeError) as exc:
            _remember_error(f"响应解析失败: {body[:400]}")
            raise LLMError(f"模型响应无法解析：{body[:400]}") from exc

    # -- 流式 -----------------------------------------------------------
    def stream(
        self,
        messages: list[dict],
        temperature: float | None = None,
        max_tokens: int | None = None,
        model: str | None = None,
    ) -> Iterator[str]:
        """逐段产出正文增量。

        推理模型会在流里额外吐 `reasoning_content`（内心思考），这里整段丢掉，
        否则她会把内心独白直接念给你听。若额度被思考吃光导致正文为空，自动加倍重试。
        """
        budget = int(max_tokens or self.max_tokens)
        for attempt in range(2):
            result = self._stream_once(messages, temperature, budget, model)
            got_content = False
            events = result["events"]
            try:
                for kind, text in events:
                    if kind == "content":
                        got_content = True
                        yield text
            finally:
                events.close()
            if got_content:
                _clear_error()
                return
            if not result["reasoning_only"]:
                return
            last = attempt == 1
            _remember_error(
                f"流式正文为空：思考用了约 {result['reasoning_tokens']} tokens"
                f"（max_tokens={budget}）"
                + ("，重试后仍然没有正文" if last else "，已提高额度重试")
            )
            budget = max(budget * 2, REASONING_RETRY_FLOOR)

    def _stream_once(
        self,
        messages: list[dict],
        temperature: float | None,
        max_tokens: int,
        model: str | None,
    ) -> dict:
        if not self.available:
            raise LLMError("未配置 api_key，无法调用模型")
        payload = {
            "model": model or self.model,
            "messages": messages,
            "temperature": self.temperature if temperature is None else temperature,
            "max_tokens": max_tokens,
            "top_p": self.top_p,
            "stream": True,
        }
        try:
            resp = self._request("/chat/completions", payload, stream=True)
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")[:600]
            _remember_error(f"HTTP {exc.code}: {detail}")
            raise LLMError(f"模型接口返回 HTTP {exc.code}：{detail}") from exc
        except Exception as exc:
            _remember_error(f"{type(exc).__name__}: {exc}")
            raise LLMError(f"无法连接模型接口（{type(exc).__name__}: {exc}）") from exc

        result = {"reasoning_only": False, "reasoning_tokens": 0, "completion_tokens": 0}

        def read_events():
            reasoning_chars = 0
            got_content = False
            try:
                for raw in resp:
                    line = raw.decode("utf-8", "replace").strip()
                    if not line or line.startswith(":") or not line.startswith("data:"):
                        continue
                    chunk = line[5:].strip()
                    if chunk == "[DONE]":
                        break
                    try:
                        data = json.loads(chunk)
                    except json.JSONDecodeError:
                        continue
                    usage = data.get("usage") or {}
                    if usage:
                        result["completion_tokens"] = int(usage.get("completion_tokens") or result["completion_tokens"])
                        details = usage.get("completion_tokens_details") or {}
                        result["reasoning_tokens"] = int(details.get("reasoning_tokens") or result["reasoning_tokens"])
                    choices = data.get("choices") or []
                    if not choices:
                        continue
                    delta = choices[0].get("delta") or {}
                    thinking = delta.get("reasoning_content")
                    if thinking:
                        reasoning_chars += len(thinking)
                    piece = delta.get("content")
                    if piece:
                        got_content = True
                        # 到一段就交给界面/朗读器；不能先攒完整段回复。
                        yield "content", piece
            except Exception as exc:
                _remember_error(f"流式连接中断：{type(exc).__name__}: {exc}")
                raise LLMError(f"流式连接中断：{type(exc).__name__}: {exc}") from exc
            finally:
                result["reasoning_only"] = not got_content and (reasoning_chars > 0 or result["reasoning_tokens"] > 0)
                result["reasoning_tokens"] = result["reasoning_tokens"] or reasoning_chars // 3
                resp.close()

        result["events"] = read_events()
        return result

    # -- 模型清单（用于自检） -------------------------------------------
    def list_models(self) -> list[str]:
        if not self.available:
            raise LLMError("未配置 api_key")
        try:
            with self._request("/models", None, method="GET") as resp:
                data = json.loads(resp.read().decode("utf-8", "replace"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")[:400]
            raise LLMError(f"HTTP {exc.code}: {detail}") from exc
        except Exception as exc:
            raise LLMError(f"{type(exc).__name__}: {exc}") from exc
        return [item.get("id", "") for item in data.get("data", []) if item.get("id")]


def _remember_error(text: str) -> None:
    """记下一条**尚未恢复**的错误（会显示在网页顶部）。"""
    global LAST_ERROR
    LAST_ERROR = text
    # 留一份历史，方便事后排查（网页不显示，控制台/日志里有）
    RECENT_ISSUES.append({"at": time.strftime("%H:%M:%S"), "text": text})
    del RECENT_ISSUES[:-20]
    if DEBUG:
        print(f"[llm] {text}")


def _clear_error() -> None:
    """调用成功时清掉报错。

    为什么必须清：这条错误会以红字挂在网页顶上。如果一次失败之后
    自动重试成功了，却还把红字留着，用户会以为坏了 ——
    实际上那次调用已经自己恢复。留历史在 RECENT_ISSUES 里就够了。
    """
    global LAST_ERROR
    if LAST_ERROR is not None:
        LAST_ERROR = None


# --------------------------------------------------------------------------
# 离线兜底回复：不联网也能体验人格与记忆
# --------------------------------------------------------------------------

INTENTS: list[tuple[str, list[str]]] = [
    ("greet", ["你好", "在吗", "hi", "hello", "早", "晚安", "晚上好", "早上好"]),
    ("tired", ["累", "困", "烦", "难受", "不开心", "难过", "压力", "焦虑", "emo"]),
    ("praise", ["喜欢你", "想你", "爱你", "好可爱", "真好"]),
    ("question", ["怎么", "为什么", "能不能", "可以吗", "是什么", "多少", "?", "？"]),
    ("eat", ["吃", "饿", "外卖", "饭"]),
    ("work", ["作业", "报告", "考试", "面试", "代码", "项目", "加班", "论文"]),
]


def _detect_intent(text: str) -> str:
    for name, hints in INTENTS:
        if any(hint in text for hint in hints):
            return name
    return "chat"


OFFLINE_TEMPLATES = {
    "greet": ["{call}，我在的。", "嗯嗯我在，怎么啦？", "{call}~ 我在，刚还在想你会不会来。"],
    "tired": ["先别硬撑，深呼吸一下。要不要跟我说说是哪一步最磨人？",
              "听起来是真的很累。要不先歇十分钟，我在这儿等你。"],
    "praise": ["诶……怎么突然说这个，我记下了。", "被你这么一说我有点不好意思了。"],
    "question": ["我这边现在是离线模式，接上模型才能好好回答你这个问题。不过你先说说具体卡在哪，我陪你想。"],
    "eat": ["吃了吗？别又拖到很晚。", "记得吃点热的，别老是随便对付。"],
    "work": ["那件事推进到哪一步了？", "别一次扛太多，先做最要紧的那一小块。"],
    "chat": ["嗯嗯，然后呢？", "我在听，你接着说。", "这个我记下来了。"],
}


def offline_reply(user_text: str, memories: list[dict], stage: str, config) -> str:
    call = config.get("persona", "user_call_name", "") or ""
    intent = _detect_intent(user_text)
    templates = OFFLINE_TEMPLATES.get(intent, OFFLINE_TEMPLATES["chat"])
    line = random.choice(templates).format(call=call or "你")
    if intent == "greet" and call:
        line = line.replace("你，", f"{call}，")
    extra = ""
    if memories and intent in ("work", "tired", "chat"):
        top = memories[0]
        content = (top.get("content") or "").strip("。 ")
        if len(content) > 34:
            content = content[:34] + "…"
        if top.get("type") in ("commitment", "temporary", "profile", "preference"):
            extra = f"（我还记得：{content}）"
    note = "\n\n_离线模式：在设置里填好 api_key，就会有真正的模型回复。_"
    return f"{line}{extra}{note}"


def offline_proactive(reason: str, detail: str, stage: str, config) -> str:
    call = config.get("persona", "user_call_name", "") or "你"
    if reason == "reminder":
        return f"{call}，{detail}——别忘了。"
    if reason == "inactivity":
        return f"{call}，好几天没见你说话了，最近还好吗？"
    if reason == "morning":
        return f"早，{call}。今天有什么要忙的？"
    if reason == "evening":
        return f"晚上好，{call}，今天过得怎么样？"
    current_hour = now().hour
    if current_hour >= 22 or current_hour < 7:
        return "SKIP"
    return f"在忙吗？突然想问问你今天怎么样。"


__all__ = [
    "LLM", "LLMError", "EmptyCompletion", "offline_reply", "offline_proactive",
    "mask_key", "LAST_ERROR",
]
