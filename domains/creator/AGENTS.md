# 创作域 · 就近说明书（子目录版）

> 只讲**创作域**。全局规矩以仓库根 `AGENTS.md` / `AI开工令.md` 为准，冲突时根文件优先。

## 这个域做什么
内容创作工具箱，`domain.py` 里是 7 种工具模式；配套：
文案生成（`ai_copywriter.py`）、OCR（`ocr_engine.py`）、语音转文字（`speech_to_text.py`）、
TTS（`tts_engine.py`）、音频提取（`audio_extractor.py`）、去水印（`watermark_remover.py`）、
桌面视图（`creator_gui.py`）。

**没有独立网页 Hub**，走模块调用。

## 测试怎么跑
```
E:\Python314\python.exe -m pytest tests/unit/test_creator_domain.py -q
```

## 红线
- 需要联网/调模型的工具，失败要说清「哪个模型、什么错」，不许返回空字符串当成功。
- 生成内容要留痕（用了哪个模型/提示词），否则事后无法复现、无法定责。
- 用户素材（图片/音频）是私人文件：不许上传到未在配置里登记的服务。
