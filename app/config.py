"""配置加载：默认值 <- config.json <- 环境变量 <- 命令行。

不依赖任何第三方库，纯标准库实现。
"""

from __future__ import annotations

import copy
import json
import os
import threading
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
from .runtime_paths import PATHS
CONFIG_PATH = PATHS.config
EXAMPLE_PATH = ROOT / "config.example.json"
DATA_DIR = PATHS.data
LOG_PATH = DATA_DIR / "server.log"
PID_PATH = DATA_DIR / "server.pid"

DEFAULTS: dict[str, Any] = {
    "persona": {
        "name": "可乐",
        "user_call_name": "",
        "traits": ["温柔", "有点调皮", "说话直接不绕弯"],
        "catchphrases": ["嗯嗯", "诶", "好啦"],
        "relationship_style": "像相处很久的女朋友，会主动关心，但不查岗、不施压、不道德绑架",
        "extra_prompt": "",
        # 她有没有"自己的生活"：none（只谈情绪）/ virtual（有虚拟日常，默认）/ full（完全当现实女友）
        "presence": "virtual",
        # 被直接问"你是不是 AI"时怎么答：
        #   honest  = 坦诚承认（默认，信息真实但会打断沉浸感）
        #   persona = 不主动谈技术本质，也不编造人类身世，
        #             追问时表达"我说不清/不太想聊这个"
        "self_disclosure": "honest",
    },
    "llm": {
        "base_url": "https://api.deepseek.com/v1",
        "api_key": "",
        "model": "deepseek-flash",
        "temperature": 0.85,
        # 主动开口单独用更高温度，否则会反复说同一句话
        "proactive_temperature": 1.1,
        # 视觉模型（留空则复用语音那家的密钥，同平台已实测支持）
        # 视觉模型。别用 8B：实测它被服务端限流，一次要 150~180 秒，
# 而 30B-A3B / 32B 只要 2~3 秒（更大的反而快 60 倍）。
        "vision_model": "Qwen/Qwen3-VL-30B-A3B-Instruct",
        "vision_base_url": "",
        "vision_api_key": "",
        # 注意：推理模型的 max_tokens 是「内部思考 + 正文」共享的，太小会导致正文为空。
        # 实测一轮正常聊天：输入约 730（缓存命中 512），输出约 130（思考 40~100），足够用。
        "max_tokens": 1024,
        "top_p": 0.95,
        "timeout": 60,
        "history_limit": 24,
        "memory_top_k": 6,
    },
    "server": {"host": "127.0.0.1", "port": 8721},
    "proactive": {
        "enabled": False,
        # 每天最多主动联系几次。8 次大致对应"活跃时段每 1.5~2 小时一次"。
        "daily_limit": 10,
        # 每小时上限，防止连续冒消息
        "max_per_hour": 2,
        # 两条主动消息之间至少隔多久（分钟）——这是"不显得机械"的关键闸门
        "min_gap_minutes": 70,
        "quiet_hours": [23, 8],
        "inactivity_hours": 20,
        # 多久没消息就"重新起个话头"（比 inactivity 轻一档，日常主力触发）
        "reengage_hours": 2.5,
        "reminder_lead_minutes": 30,
        "morning_greeting": True,
        "evening_greeting": True,
        # 饭点关心
        "mealtime_checkin": True,
        # 他在熬夜时劝一句休息
        "winding_down": True,
        # 追一下未完结的旧话题 / 关心他之前不好的情绪
        "followup_enabled": True,
        # 主动找他的时候也出声（合成后在本机播放）
        "voice_on_proactive": False,
        "random_enabled": False,
        "webhook_url": "",
        # 独处活动与已注册电脑应用
        "entertainment_enabled": True,
        "entertainment_interval_minutes": 20,
        "entertainment_idle_minutes": 10,
    },
    "computer": {"enabled": False, "autonomous_apps": False,
                 "app_interval_minutes": 45, "app_daily_limit": 8,
                 "observe_windows": False, "control_entertainment": False,
                 "autonomous_content": False, "content_interval_minutes": 20,
                 "content_daily_limit": 24,
                 "entertainment_topics": ["熊出没", "自然风景", "科普动画", "轻音乐"]},
    "memory": {
        "auto_extract": True,
        "use_llm_extract": True,
        "retention_days": 0,
    },
    "voice": {
        # 录音怎么结束：
        #   auto   = 听到你说完（连续静音）就结束，listen_seconds 只是上限
        #   manual = 按回车结束
        #   fixed  = 老行为，录满 listen_seconds
        "listen_mode": "auto",
        "silence_stop_ms": 1100,     # 连续静音多久算"说完了"
        "min_speech_ms": 350,        # 至少要说这么久才允许自动结束
        "start_timeout_ms": 5000,    # 一直没开口，等这么久就放弃
        # 合成：auto 会优先用 edge-tts（更自然），没有就退回系统自带
        "tts_backend": "auto",
        "sapi_rate": 0,
        "edge_voice": "zh-CN-XiaoxiaoNeural",
        # 识别：auto 会优先用云端（准），没有配置就退回系统自带（离线但一般）
        "stt_backend": "auto",
        "stt_provider": "",            # 留空按 stt_base_url 自动判断
        "stt_base_url": "",
        "stt_api_key": "",
        "stt_model": "",
        "stt_region": "",              # 仅 Azure 需要
        "listen_seconds": 6,
    },
    "emotion": {
        # 情绪模块：让她有"当下心情"，而不是永远一个调子
        "enabled": True,
        # 波动幅度：A=小（一直温和）/ B=中等（默认）/ C=大（容易闹别扭）
        "amplitude": "B",
        # 是否让心情影响语速（开心说快点、低落说慢点）
        "affect_voice": True,
        # 是否让心情影响停顿长度（兴奋时紧凑、失落时拖长）
        "affect_pauses": True,
        # 每天的状态起点不一样（今天精力特别好 / 明天有点懒）
        "daily_variation": True,
        # 她能察觉你离开多久、她被开启过几次
        "presence_awareness": True,
        # 是否读取真实室外天气（联网，按 IP 定位，不索取地址）
        "weather": False,
        # 她自己写下的想法（两次对话之间想的事）
        "journal": True,
    },
    "vision": {
        # 视觉默认关闭：要显式打开才会拍照。
        # 开启后只在你说"看看我"这类话时抓一帧，不做后台定时抓拍。
        "enabled": False,
        # 用第几个摄像头（0 一般是内置摄像头；虚拟摄像头会被自动跳过）
        "camera_index": 0,
        # 是否把拍到的照片留在 data/vision/ 下。默认不留（看完即删）。
        "keep_photos": False,
        # 抓帧时弹取景框，让你看到"她此刻看到的画面"（按 ESC 可立刻关掉）
        "show_preview": True,
    },
    "life": {"enabled": False, "autonomous_camera": False, "camera_interval_minutes": 90,
             "camera_daily_limit": 4, "creative_activities": False, "relax_interval_minutes": 40,
             "daily_diary": False, "diary_hour": 22},
    "video": {"enabled": False, "autonomous": False, "daily_limit": 2,
              "max_minutes": 30, "max_download_mb": 300},
    "ui": {"show_memory_used": True},
}

# 环境变量覆盖表：DSH_AGF_<段>_<键>
ENV_MAP = {
    "DSH_AGF_API_KEY": ("llm", "api_key"),
    "DSH_AGF_BASE_URL": ("llm", "base_url"),
    "DSH_AGF_MODEL": ("llm", "model"),
    "DSH_AGF_PORT": ("server", "port"),
    "DSH_AGF_NAME": ("persona", "name"),
    # 常见第三方变量也顺手支持
    "OPENAI_API_KEY": ("llm", "api_key"),
    "OPENAI_BASE_URL": ("llm", "base_url"),
    "DEEPSEEK_API_KEY": ("llm", "api_key"),
}


def _deep_merge(base: dict, override: dict) -> dict:
    out = copy.deepcopy(base)
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _deep_merge(out[key], value)
        else:
            out[key] = value
    return out


def _coerce(section: str, key: str, value: Any) -> Any:
    default = DEFAULTS.get(section, {}).get(key)
    if isinstance(default, bool):
        return str(value).strip().lower() in {"1", "true", "yes", "on", "是"}
    if isinstance(default, int) and not isinstance(default, bool):
        try:
            return int(value)
        except (TypeError, ValueError):
            return default
    if isinstance(default, float):
        try:
            return float(value)
        except (TypeError, ValueError):
            return default
    if isinstance(default, list):
        if isinstance(value, str):
            return [v for v in (part.strip() for part in value.split(",")) if v]
        return value
    return value


# 用过的旧角色名。仅用于**兼容历史数据**（例如把数据库里旧的默认对话标题纠正过来）。
# 以后每次改名，把旧名字追加到这里，老数据就能在启动时自动被纠正。
LEGACY_PERSONA_NAMES = (
    "\u5c0f\u5b81",   # 小宁
)

REDACTED = "********"
SECRET_FIELDS = ("api_key", "stt_api_key", "tts_api_key", "vision_api_key")


def _strip_placeholders(patch: dict) -> dict:
    """把前端回传的占位符丢掉，避免用 ******** 覆盖掉真实密钥。"""
    out: dict = {}
    for key, value in (patch or {}).items():
        if isinstance(value, dict):
            out[key] = _strip_placeholders(value)
        elif key in SECRET_FIELDS and isinstance(value, str) and value.strip() == REDACTED:
            continue
        else:
            out[key] = value
    return out


def redact(data: dict) -> dict:
    """返回给接口/页面前，把密钥换成占位符，绝不明文外传。"""
    out: dict = {}
    for key, value in (data or {}).items():
        if isinstance(value, dict):
            out[key] = redact(value)
        elif key in SECRET_FIELDS and value:
            out[key] = REDACTED
        else:
            out[key] = value
    return out


class Config:
    """线程安全的配置容器，支持运行时热更新并落盘。"""

    def __init__(self, path: Path | None = None) -> None:
        self.path = path or CONFIG_PATH
        self.personal_instance = path is None and PATHS.managed
        self._lock = threading.RLock()
        data = copy.deepcopy(DEFAULTS)
        if self.personal_instance:
            data["server"]["port"] = PATHS.port
        if self.path.exists():
            try:
                data = _deep_merge(data, json.loads(self.path.read_text(encoding="utf-8")))
            except (OSError, json.JSONDecodeError) as exc:  # 配置坏了不能挡住启动
                print(f"[config] 读取 {self.path.name} 失败，使用默认值：{exc}")
        self.life_path = self.path.with_name('kele-life.settings.json')
        if self.life_path.exists():
            try:
                extra=json.loads(self.life_path.read_text(encoding='utf-8'))
                data=_deep_merge(data,{k:v for k,v in extra.items() if k in ('life','video')})
            except (OSError,ValueError):print('[config] 可乐生活设置未读取，保留原配置')
        for env_name, (section, key) in ENV_MAP.items():
            raw = os.environ.get(env_name)
            if raw:
                data.setdefault(section, {})[key] = _coerce(section, key, raw)
        self._data = data

    # -- 读 -------------------------------------------------------------
    def get(self, section: str, key: str, default: Any = None) -> Any:
        with self._lock:
            return self._data.get(section, {}).get(key, default)

    def section(self, name: str) -> dict:
        with self._lock:
            return copy.deepcopy(self._data.get(name, {}))

    def snapshot(self) -> dict:
        with self._lock:
            return copy.deepcopy(self._data)

    # -- 写 -------------------------------------------------------------
    def update(self, patch: dict, persist: bool = True) -> dict:
        """合并配置。persist=False 时只改内存，不写磁盘。

        为什么加这个开关：`update()` 默认会把配置写回 config.json。
        测试里如果直接用它，会**覆盖用户的真实配置** ——
        实测导致用户想要的"主动出声"被测试改成关闭两次。
        所以测试和临时演示一律用 persist=False。
        """
        with self._lock:
            self._data = _deep_merge(self._data, _strip_placeholders(patch or {}))
            if persist:
                if patch and set(patch).issubset({'life','video'}):
                    # 新功能保存单独文件，不改用户原config.json。
                    self.life_path.parent.mkdir(parents=True,exist_ok=True)
                    self.life_path.write_text(json.dumps({k:self._data[k] for k in ('life','video')},ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
                else:self.save()
            return copy.deepcopy(self._data)

    def save(self) -> None:
        with self._lock:
            import os,uuid
            self.path.parent.mkdir(parents=True,exist_ok=True)
            text = json.dumps(self._data, ensure_ascii=False, indent=2)
            temporary=self.path.with_name(self.path.name+"."+uuid.uuid4().hex+".tmp")
            with temporary.open("x",encoding="utf-8") as handle:handle.write(text+"\n")
            os.replace(temporary,self.path)


CONFIG = Config()

__all__ = [
    "CONFIG", "Config", "DEFAULTS", "ROOT", "DATA_DIR", "CONFIG_PATH", "LOG_PATH",
    "PID_PATH", "REDACTED", "redact",
]
