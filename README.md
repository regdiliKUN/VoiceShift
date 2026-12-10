**简体中文** | [English](README.en.md) | [日本語](README.ja.md)

# VoiceShift 声变 · AI 变声器

本地 GPU + 云端 GPU 混合算力的 Windows 变声器，原生桌面窗口（Qt），不是网页。

## 三种变声方式

| 方式 | 原理 | 能做什么 | 算力 | 实时 |
|---|---|---|---|---|
| **AI 音色替换 (RVC)** | ContentVec 提取"说了什么" + F0 保留语调 + 目标说话人生成器重新发声 | 把你的声音**换成另一个人的声音** | 本地 GPU (DirectML) 或云端 GPU | ✅ |
| **声码器变声 (WORLD)** | 分解为基频/频谱包络/非周期成分后重合成 | 男↔女、童声、大叔、机器人、耳语；音调与共振峰**独立**调节 | CPU | ✅ |
| **ElevenLabs 换声** | 商业 Speech-to-Speech API | 声音库 / 你克隆的声音，质量最高 | 云端 | 文件 |

## 混合算力路由
- **本地优先**：有模型且本地能跑就本地跑，出错自动切云端。
- **云端优先**：云端在线就用云端（笔记本 / 无独显），断网自动回落本地。
- 实时模式下若某一侧连续超出延迟预算（约 2~3 秒），会自动降级到另一侧。
- 同名 RVC 模型可以同时放在本地和云端，音色列表会标注「本地+云端」。

## 快速开始
1. 双击桌面「VoiceShift 声变」（右键 → 打开文件所在的位置 即可进入本地包体）。
2. 选一个声码器预设（无需任何模型）→ 选择麦克风和输出 → 开始变声。
3. AI 音色：把 `vec-768-layer-12.onnx` 放入 `models\contentvec\`，RVC 导出的 `.onnx` 放入 `models\rvc\`（或在「音色库」页导入）。
4. 在 QQ/微信/Discord/游戏中使用：安装 VB-Audio Virtual Cable，「变声输出」选 *CABLE Input*，聊天软件麦克风选 *CABLE Output*。

## 云端节点部署（自建 GPU）
```bash
cd server
pip install -r requirements.txt
export VOICESHIFT_TOKEN=换成你的密钥
python server.py --port 8765 --models ./models    # models 目录结构与本地相同
```
然后在「算力与云端」填写 `http://服务器IP:8765` 和令牌。若想用只需一段参考音频的零样本换声（如 Seed-VC），可在该服务里按 `/v1/convert` 同样的接口接入。

## 包体结构
```
VoiceShift\
  VoiceShift.exe      主程序
  runtime\            运行库（勿动）
  models\rvc\         AI 音色模型
  models\contentvec\  特征模型
  output\             文件转换结果
  data\               设置与日志
  server\             云端节点源码
```

## 开发
```powershell
.venv\Scripts\python main.py          # 运行
.venv\Scripts\python tests\test_core.py
powershell -ExecutionPolicy Bypass -File build.ps1   # 打包 + 创建桌面快捷方式
```

⚠ 请只使用你本人或已获授权的声音，不得用于冒充他人、诈骗等违法用途。
