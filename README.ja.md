[简体中文](README.md) | [English](README.en.md) | **日本語**

# VoiceShift 声変 · AI ボイスチェンジャー

ローカル GPU + クラウド GPU のハイブリッド計算を使う Windows 用ボイスチェンジャーです。Web ページではなく、ネイティブのデスクトップウィンドウ（Qt）です。

> **注意：** 画面は現在 **中国語** です。

## 3 つの変声方式

| 方式 | 仕組み | できること | 計算資源 | リアルタイム |
|---|---|---|---|---|
| **AI 声質の置き換え (RVC)** | ContentVec で「何を話したか」を抽出 + F0 で抑揚を保持 + 目標話者の生成器で発声し直す | あなたの声を**別の人の声に変える** | ローカル GPU (DirectML) またはクラウド GPU | ✅ |
| **ボコーダー変声 (WORLD)** | 基本周波数 / スペクトル包絡 / 非周期成分に分解してから再合成 | 男↔女、子どもの声、おじさん、ロボット、ささやき。ピッチとフォルマントを**独立して**調整 | CPU | ✅ |
| **ElevenLabs 変声** | 商用の Speech-to-Speech API | ボイスライブラリ / 自分でクローンした声。品質は最高 | クラウド | ファイル |

## ハイブリッド計算のルーティング
- **ローカル優先**：モデルがありローカルで動くならローカルで実行し、エラー時は自動でクラウドに切り替え。
- **クラウド優先**：クラウドがオンラインならクラウドを使い（ノート PC / 独立 GPU なし）、ネットが切れたら自動でローカルに戻る。
- リアルタイムモードで一方が遅延の予算（約 2〜3 秒）を続けて超えると、自動でもう一方に切り替わる。
- 同じ名前の RVC モデルをローカルとクラウドの両方に置くことができ、声の一覧に「ローカル+クラウド」と表示される。

## クイックスタート
1. デスクトップの「VoiceShift 声变」をダブルクリック（右クリック → ファイルの場所を開く でローカルのパッケージフォルダに入れます）。
2. ボコーダーのプリセットを選ぶ（モデル不要）→ マイクと出力を選ぶ → 変声を開始。
3. AI の声：`vec-768-layer-12.onnx` を `models\contentvec\` に、RVC で書き出した `.onnx` を `models\rvc\` に入れます（または「声ライブラリ」ページで読み込み）。
4. QQ / WeChat / Discord / ゲームで使うには：VB-Audio Virtual Cable をインストールし、「変声出力」に *CABLE Input*、チャットソフトのマイクに *CABLE Output* を選びます。

## クラウドノードの構築（自前の GPU）
```bash
cd server
pip install -r requirements.txt
export VOICESHIFT_TOKEN=自分のキーに置き換え
python server.py --port 8765 --models ./models    # models フォルダの構成はローカルと同じ
```
その後「計算資源とクラウド」に `http://サーバーの IP:8765` とトークンを入力します。参考音声 1 つだけで済むゼロショットの声変換（Seed-VC など）を使いたい場合は、このサービスに同じ `/v1/convert` インターフェースで組み込めます。

## パッケージ構成
```
VoiceShift\
  VoiceShift.exe      本体
  runtime\            ランタイム（触らないこと）
  models\rvc\         AI の声のモデル
  models\contentvec\  特徴量モデル
  output\             ファイル変換の結果
  data\               設定とログ
  server\             クラウドノードのソース
```

## 開発
```powershell
.venv\Scripts\python main.py          # 実行
.venv\Scripts\python tests\test_core.py
powershell -ExecutionPolicy Bypass -File build.ps1   # パッケージ化 + デスクトップショートカット作成
```

⚠ 自分の声、または許可を得た声だけを使ってください。他人へのなりすまし、詐欺などの違法な用途に使ってはいけません。
