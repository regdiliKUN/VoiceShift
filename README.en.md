[简体中文](README.md) | **English** | [日本語](README.ja.md)

# VoiceShift · AI Voice Changer

A Windows voice changer using hybrid local GPU + cloud GPU compute, with a native desktop window (Qt), not a web page.

> **Note:** the interface is currently in **Chinese**.

## Three ways to change your voice

| Method | How it works | What it can do | Compute | Real time |
|---|---|---|---|---|
| **AI timbre replacement (RVC)** | ContentVec extracts "what was said" + F0 keeps intonation + a target-speaker generator re-voices it | **Turns your voice into someone else's** | Local GPU (DirectML) or cloud GPU | ✅ |
| **Vocoder voice change (WORLD)** | Decomposes into fundamental frequency / spectral envelope / aperiodicity and resynthesises | Male↔female, child, older man, robot, whisper; pitch and formants adjusted **independently** | CPU | ✅ |
| **ElevenLabs voice change** | Commercial Speech-to-Speech API | Voice library / voices you cloned, highest quality | Cloud | Files |

## Hybrid compute routing
- **Local first**: if a model exists and runs locally, it runs locally; on errors it switches to the cloud automatically.
- **Cloud first**: uses the cloud when it's online (laptops / no discrete GPU); falls back to local automatically when the network drops.
- In real-time mode, if one side repeatedly exceeds the latency budget (about 2–3 s), it automatically downgrades to the other.
- An RVC model with the same name can live both locally and in the cloud; the voice list marks it "local + cloud".

## Quick start
1. Double-click "VoiceShift 声变" on the desktop (right-click → Open file location takes you to the local package).
2. Choose a vocoder preset (no models needed) → choose microphone and output → start.
3. AI voices: put `vec-768-layer-12.onnx` into `models\contentvec\` and RVC-exported `.onnx` files into `models\rvc\` (or import them on the "Voice library" page).
4. To use it in QQ / WeChat / Discord / games: install VB-Audio Virtual Cable, set "voice output" to *CABLE Input*, and set the chat app's microphone to *CABLE Output*.

## Deploying a cloud node (your own GPU)
```bash
cd server
pip install -r requirements.txt
export VOICESHIFT_TOKEN=replace-with-your-key
python server.py --port 8765 --models ./models    # the models folder has the same structure as locally
```
Then enter `http://<server IP>:8765` and the token under "Compute and cloud". If you want zero-shot voice conversion that needs only one reference clip (such as Seed-VC), plug it into that service using the same `/v1/convert` interface.

## Package structure
```
VoiceShift\
  VoiceShift.exe      main program
  runtime\            runtime libraries (don't touch)
  models\rvc\         AI voice models
  models\contentvec\  feature model
  output\             file conversion results
  data\               settings and logs
  server\             cloud node source
```

## Development
```powershell
.venv\Scripts\python main.py          # run
.venv\Scripts\python tests\test_core.py
powershell -ExecutionPolicy Bypass -File build.ps1   # package + create desktop shortcut
```

⚠ Only use your own voice or voices you are authorised to use. Never use it to impersonate others, commit fraud or for any other illegal purpose.
