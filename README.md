# AstrBot 硅基流动 TTS 插件

基于硅基流动 `FunAudioLLM/CosyVoice2-0.5B` 模型的 AstrBot 语音合成插件，支持让大模型按场景判断是否发送语音，并用不同情绪风格合成语音消息。

## 功能特性

- 提供 `siliconflow_tts_decide` 工具，用于判断短回复是否适合转成语音。
- 提供 `siliconflow_tts_send_voice` 工具，用于合成并发送语音消息。
- 支持手动命令 `/sf_tts 平静 要说的话`。
- 支持通过情绪提示词模拟不同朗读风格。
- 自动清理 `&&happy&&` 这类表情标签，避免标签被读进语音。

## 支持的情绪

- 悲伤
- 平静
- 高兴
- 愤怒
- 疑问
- 温柔
- 惊讶

## 配置说明

在 AstrBot 插件配置页填写硅基流动 API Key。通常只需要配置 `api_key`，如果你的账号使用了自定义音色，可以同步调整 `voice`。

常用配置项：

- `api_key`：硅基流动 API Key。
- `base_url`：硅基流动接口地址，默认 `https://api.siliconflow.cn`。
- `model`：语音合成模型，默认 `FunAudioLLM/CosyVoice2-0.5B`。
- `voice`：音色名称，默认 `FunAudioLLM/CosyVoice2-0.5B:alex`。
- `response_format`：音频格式，默认 `mp3`。
- `speed`：语速，默认 `1.0`。
- `gain`：音量增益，默认 `0.0`。
- `max_text_length`：单条语音的最大文本长度，默认 `300`。
- `enable_llm_tool`：是否注册大模型工具，默认开启。
- `emotion_rules`：各情绪对应的朗读风格提示词。

## 安装方式

将插件目录放入 AstrBot 的 `data/plugins` 目录，重启 AstrBot 或在插件管理页重载插件。

## 使用方式

手动发送语音：

```text
/sf_tts 温柔 今天也要加油。
```

大模型工具启用后，AstrBot 可在合适场景自动调用插件发送语音。
