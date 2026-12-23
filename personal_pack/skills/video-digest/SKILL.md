---
name: video-digest
description: 真实浏览器与多模态看视频总结技能。支持 YouTube、Bilibili、X(Twitter) 视频、学校录播（Panopto/Canvas）与本地视频：优先极速拉取字幕与章节，无字幕或需看 PPT/板书时抽取关键帧交给多模态视觉模型或通过真实浏览器观看总结。当用户丢来视频链接或说“帮我看这个视频讲了啥”时激活。
---

# Video Digest（看视频总结技能）

当用户发来视频链接或要求看某个网页里的视频并总结内容时，按以下从快到深的三级管线执行：

## 管线选择策略（快、准、省 Token）

### Level 1：字幕 + 元数据极速模式（首选，适用于 YouTube / B站 / 公开课程）
使用 `yt-dlp` 拉取标题、描述、章节与字幕，不下载整部大体积视频：
```bash
yt-dlp --skip-download --write-auto-subs --write-subs --sub-langs "zh.*,en.*" \
  --sub-format "vtt/srt/best" --print-json -o "/tmp/vid_%(id)s" "<VIDEO_URL>"
```
解析字幕文本（去重时间戳噪音）后直接总结。

### Level 2：关键帧视觉分析（适用于含 PPT、代码、数学板书或无字幕的视频）
如果用户关心画面内容（比如课程 PPT、推导板书、演示 Demo）或视频没有字幕：
1. 下载低分辨率/中等清晰度视频（限制 480p/720p 以节省 VPS 流量和磁盘）：
   ```bash
   yt-dlp -f "bestvideo[height<=720]+bestaudio/best[height<=720]/best" \
     -o "/tmp/vid_%(id)s.%(ext)s" "<VIDEO_URL>"
   ```
2. 用 `ffmpeg` 按场景变化或固定间隔抽取关键帧（控制在 6–12 张代表性帧，避免刷爆上下文）：
   ```bash
   mkdir -p /tmp/vid_frames
   ffmpeg -y -i "/tmp/vid_file.mp4" -vf "select='gt(scene,0.35)',scale=1024:-1" -vsync vfr -frames:v 12 "/tmp/vid_frames/frame_%02d.jpg"
   ```
3. 若无字幕且有清晰语音，如有可用 STT 工具则转写音频；同时调用视觉工具（或直接将关键帧交由原生多模态模型 DeepSeek V4.1-Flash / Gemini 分析）识别画面里的文字、图表与公式。
4. 分析完务必清理 `/tmp/vid_*` 临时文件，防止撑爆磁盘。

### Level 3：真实浏览器登录观看模式（适用于需要校园登录的 Panopto / Canvas 录播 / X 视频）
当 URL 需要登录态（例如学校内网录播、X 平台登录可见视频）导致 `yt-dlp` 无法直接访问时：
1. 使用真实浏览器工具（Bot Desktop / Playwright Chromium，复用持久化登录 Profile）打开目标页面。
2. 若页面要求登录，提示用户在 WebUI 的 `Screen` 窗口手动接管登录一次即可持久保持登录态。
3. 开启页面自带字幕/Transcript 面板读取完整文字稿，并按需截屏关键 PPT 页面做多模态解读。

## 输出格式规范
输出结构简洁、高信息密度，默认中文：
1. **一句话结论**：这个视频核心讲了什么、值不值得花时间细看。
2. **分章节要点**（带时间戳，如 `[02:15]`）：提炼关键论点、数据、操作步骤或公式（数学公式用 LaTeX 写清）。
3. **关键画面/金句摘录**（若有 PPT/图表/原话）。
4. **可执行建议 / 与你相关的启发**（若在学业助理中触发，自动标出“可能考的重点”）。
