from __future__ import annotations

import asyncio
import base64
import os
import re
import tempfile
from typing import Any, Dict, Optional

import httpx

from astrbot import logger
from astrbot.api.event import filter
from astrbot.api.star import Context, Star, register
from astrbot.core.message.components import Plain, Record
from astrbot.core.platform.astr_message_event import AstrMessageEvent


DEFAULT_EMOTION_RULES: Dict[str, str] = {
    "悲伤": "以低沉、缓慢、带轻微气声的方式朗读；句尾自然下沉，停顿稍长，避免夸张哭腔。",
    "平静": "以自然中性的语速朗读；重音均匀，停顿稳定，不额外强调情绪词。",
    "高兴": "语速略快，音高略上扬；关键词读得更明亮，尾音轻快但不过分亢奋。",
    "愤怒": "语速偏快，吐字更硬；关键字加重，停顿更短，整体有克制的压迫感。",
    "疑问": "句尾上扬，停顿带一点试探感；疑问词稍微加重，整体保持口语自然。",
    "温柔": "语速偏慢，音色柔和；停顿更轻，句尾收得更软，适合安抚和亲近表达。",
    "惊讶": "开头语气更强，重点词突出；节奏短暂加快，尾部自然收住，避免尖锐。",
}

EMOTION_ALIASES = {
    "sad": "悲伤",
    "calm": "平静",
    "happy": "高兴",
    "angry": "愤怒",
    "question": "疑问",
    "gentle": "温柔",
    "surprised": "惊讶",
}

FALLBACK_EMOTION_PROMPTS = {
    "悲伤": "悲伤，低沉缓慢",
    "平静": "平静，自然中性",
    "高兴": "高兴，轻快明亮",
    "愤怒": "愤怒，克制偏硬",
    "疑问": "疑问，句尾上扬",
    "温柔": "温柔，柔和偏慢",
    "惊讶": "惊讶，重点突出",
}

MEME_TAG_PATTERN = re.compile(r"&&[A-Za-z][A-Za-z0-9_-]{0,31}&&")


@register(
    "astrbot_plugin_siliconflow_tts",
    "astrbot",
    "适配硅基流动 CosyVoice2 的 AstrBot 语音合成插件，支持大模型工具调用和情绪朗读风格。",
    "1.0.0",
)
class SiliconFlowTTSPlugin(Star):
    def __init__(self, context: Context, config: Optional[Dict[str, Any]] = None):
        super().__init__(context)
        self.config = config or {}
        self.api_key = str(self.config.get("api_key", "")).strip()
        self.base_url = str(self.config.get("base_url", "https://api.siliconflow.cn")).rstrip("/")
        self.model = str(self.config.get("model", "FunAudioLLM/CosyVoice2-0.5B"))
        self.voice = str(self.config.get("voice", "FunAudioLLM/CosyVoice2-0.5B:alex"))
        if self.model == "CosyVoice2-0.5B":
            self.model = "FunAudioLLM/CosyVoice2-0.5B"
        if self.voice in {"", "default"}:
            self.voice = f"{self.model}:alex"
        self.response_format = str(self.config.get("response_format", "mp3"))
        self.speed = float(self.config.get("speed", 1.0))
        self.gain = float(self.config.get("gain", 0.0))
        self.max_text_length = int(self.config.get("max_text_length", 300))
        self.tail_silence_ms = max(0, int(self.config.get("tail_silence_ms", 200)))
        self.enable_llm_tool = bool(self.config.get("enable_llm_tool", True))
        self.strict_emotion_prompt = bool(self.config.get("strict_emotion_prompt", False))
        self.emotion_prompt_max_length = max(2, int(self.config.get("emotion_prompt_max_length", 32)))
        self.emotion_rules = dict(self.config.get("emotion_rules") or DEFAULT_EMOTION_RULES)

    def _normalize_emotion(self, emotion: Optional[str], text: str = "") -> str:
        raw = (emotion or "").strip()
        raw = EMOTION_ALIASES.get(raw.lower(), raw)
        if raw in self.emotion_rules:
            return raw
        if any(word in text for word in ["为什么", "怎么", "吗", "呢", "？", "?"]):
            return "疑问"
        if any(word in text for word in ["开心", "太好了", "喜欢", "谢谢", "成功"]):
            return "高兴"
        if any(word in text for word in ["抱歉", "难过", "遗憾", "伤心"]):
            return "悲伤"
        if any(word in text for word in ["生气", "离谱", "烦", "讨厌"]):
            return "愤怒"
        if any(word in text for word in ["轻声", "温柔", "安慰", "没事"]):
            return "温柔"
        if any(word in text for word in ["惊讶", "居然", "竟然", "啊？"]):
            return "惊讶"
        return "平静"

    def _emotion_prompt(self, emotion: str) -> str:
        if self.strict_emotion_prompt:
            return emotion if emotion in self.emotion_rules else "平静"
        raw = str(self.emotion_rules.get(emotion) or FALLBACK_EMOTION_PROMPTS.get(emotion, emotion or "平静"))
        prompt = MEME_TAG_PATTERN.sub("", raw.replace("<|endofprompt|>", ""))
        prompt = re.sub(r"[\r\n\t]+", " ", prompt)
        prompt = re.sub(r"[。；;！!？?、：:,.，]+", "，", prompt)
        prompt = " ".join(prompt.split()).strip(" ，")
        if len(prompt) > self.emotion_prompt_max_length:
            prompt = prompt[: self.emotion_prompt_max_length].strip(" ，")
        return prompt or FALLBACK_EMOTION_PROMPTS.get(emotion, "平静")

    def _build_input(self, text: str, emotion: str) -> str:
        return f"{self._emotion_prompt(emotion)}<|endofprompt|>{text.strip()}"

    def _emotion_prompt_fragments(self) -> list[str]:
        fragments: list[str] = []
        for rule in self.emotion_rules.values():
            for phrase in re.split(r"[，、。；;：:,.!！?？\s]+", str(rule or "")):
                phrase = phrase.strip()
                if len(phrase) >= 4:
                    fragments.append(phrase)
        return sorted(set(fragments), key=len, reverse=True)

    def _clean_text(self, text: str) -> str:
        clean = MEME_TAG_PATTERN.sub("", str(text or ""))
        for phrase in self._emotion_prompt_fragments():
            clean = clean.replace(phrase, "")
        clean = re.sub(r"\s*([，。！？、；：,.!?])\s*", r"\1", " ".join(clean.split()))
        clean = re.sub(r"[，、；：,.!?！？]{2,}", "，", clean)
        return clean.strip("，。！？、；：,.!?")

    def _trim_text(self, text: str) -> str:
        text = self._clean_text(text)
        if len(text) > self.max_text_length:
            return text[: self.max_text_length]
        return text

    async def _synthesize(self, text: str, emotion: str) -> bytes:
        if not self.api_key:
            raise RuntimeError("SiliconFlow API key is empty")
        payload = {
            "model": self.model,
            "input": self._build_input(text, emotion),
            "voice": self.voice,
            "response_format": self.response_format,
            "speed": self.speed,
            "gain": self.gain,
        }
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        async with httpx.AsyncClient(timeout=120) as client:
            resp = await client.post(f"{self.base_url}/v1/audio/speech", headers=headers, json=payload)
            if resp.status_code >= 400:
                logger.error("SiliconFlow TTS HTTP %s: %s", resp.status_code, resp.text[:1000])
            resp.raise_for_status()
            return resp.content

    async def _extend_audio_tail(self, audio: bytes) -> bytes:
        if self.tail_silence_ms <= 0 or not audio:
            return audio
        suffix = f".{self.response_format.lower().strip() or 'mp3'}"
        if suffix == ".pcm":
            logger.warning("Skip tail silence for raw pcm response_format; use mp3/wav/opus for tail padding.")
            return audio
        with tempfile.TemporaryDirectory(prefix="sf_tts_") as tmpdir:
            src = os.path.join(tmpdir, f"input{suffix}")
            dst = os.path.join(tmpdir, f"output{suffix}")
            with open(src, "wb") as f:
                f.write(audio)
            pad_seconds = self.tail_silence_ms / 1000
            proc = await asyncio.create_subprocess_exec(
                "ffmpeg",
                "-y",
                "-hide_banner",
                "-loglevel",
                "error",
                "-i",
                src,
                "-af",
                f"apad=pad_dur={pad_seconds:.3f}",
                dst,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            _, stderr = await proc.communicate()
            if proc.returncode != 0:
                logger.warning("Failed to append TTS tail silence: %s", stderr.decode("utf-8", "ignore")[:1000])
                return audio
            with open(dst, "rb") as f:
                return f.read()

    @filter.llm_tool(name="siliconflow_tts_decide")
    async def decide_voice_tool(self, event: AstrMessageEvent, text: str, emotion: str = ""):
        """判断一段回复是否适合发语音，并返回推荐情绪。

        当用户明确要求语音、朗读、念出来，或回复文本较短且适合口语表达时可以使用。
        不要在代码、长表格、配置、报错堆栈等场景发语音。

        Args:
            text(string): 待回复文本。
            emotion(string): 可选情绪，支持悲伤、平静、高兴、愤怒、疑问、温柔、惊讶。
        """
        if not self.enable_llm_tool:
            return "{\"send_voice\": false, \"reason\": \"tool disabled\"}"
        clean = self._trim_text(text)
        selected = self._normalize_emotion(emotion, clean)
        bad_for_voice = any(mark in clean for mark in ["```", "Traceback", "{", "}", "|---"])
        should_voice = bool(clean) and not bad_for_voice and len(clean) <= self.max_text_length
        return f"{{\"send_voice\": {str(should_voice).lower()}, \"emotion\": \"{selected}\"}}"

    @filter.llm_tool(name="siliconflow_tts_send_voice")
    async def send_voice_tool(self, event: AstrMessageEvent, text: str, emotion: str = "平静"):
        """通过 SiliconFlow CosyVoice2-0.5B 合成并发送语音。

        仅在用户明确想听语音、适合用语音表达、或你判断语音比文字更自然时调用。
        情绪由你根据上下文选择：悲伤、平静、高兴、愤怒、疑问、温柔、惊讶。
        不要对代码块、长配置、表格、日志和复杂技术说明调用。

        Args:
            text(string): 要合成为语音的文本，尽量短句口语化。
            emotion(string): 情绪标签，支持悲伤、平静、高兴、愤怒、疑问、温柔、惊讶。
        """
        if not self.enable_llm_tool:
            return "[TOOL_UNAVAILABLE] 语音工具当前未启用。"
        clean = self._trim_text(text)
        if not clean:
            return "[TOOL_FAILED] 文本为空，无法合成语音。"
        selected = self._normalize_emotion(emotion, clean)
        try:
            audio = await self._synthesize(clean, selected)
            audio = await self._extend_audio_tail(audio)
            b64 = base64.b64encode(audio).decode("utf-8")
            await event.send(event.chain_result([Record.fromBase64(b64, text=clean)]))
            return f"[TOOL_SUCCESS] 已发送语音，情绪：{selected}。本轮不要重复发送同样的文字内容。"
        except Exception as exc:
            logger.exception("SiliconFlow TTS failed")
            return f"[TOOL_FAILED] 语音合成失败：{exc}"

    @filter.command("sf_tts")
    async def sf_tts_command(self, event: AstrMessageEvent, emotion: str = "平静", *, text: str = ""):
        """手动发送 TTS 语音。用法：/sf_tts 平静 要说的话"""
        clean = self._trim_text(text)
        if not clean:
            yield event.plain_result("用法：/sf_tts 平静 要说的话")
            return
        selected = self._normalize_emotion(emotion, clean)
        audio = await self._synthesize(clean, selected)
        audio = await self._extend_audio_tail(audio)
        b64 = base64.b64encode(audio).decode("utf-8")
        yield event.chain_result([Record.fromBase64(b64, text=clean), Plain("")])
