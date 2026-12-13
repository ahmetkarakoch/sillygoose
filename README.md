# Silly Goose (Meme Tracker)

Turn your webcam into a real-time **AI meme-flash virtual camera** for Zoom, Discord, Google Meet, FaceTime, or OBS—running 100% locally with **Google MediaPipe** (no API keys, no cloud uploads).

Upload your own meme images (or emojis), make the expression or hand pose on camera to register it, and dial in the **Accuracy** slider so normal talking never triggers false flashes.

---

## Features

* **Menu-Bar Mac App (`/Applications/Meme Tracker.app`)**: Runs cleanly in your menu bar with no Terminal window.
* **Custom Expression Trainer**: Upload any PNG/JPG/WEBP/GIF (or pick an emoji), capture a 1.5-second average of your face/hands/arms, and tune per-meme **Accuracy %** with a live match meter.
* **Virtual Camera Flash Output**: Streams your regular webcam normally and flashes your meme full-screen (with fade-in/out or hold mode) into **`OBS Virtual Camera`**.
* **Self-Contained User Data**: Stores your venv, uploaded memes, trained rules, and settings in `~/Library/Application Support/MemeTracker/`.
* **Transparent OBS Overlay**: Also serves `http://127.0.0.1:18420/overlay.html` for OBS Browser Source users.

---

## Quick Start (macOS 13–15+)

### Prerequisites
* **Xcode Command Line Tools**: `xcode-select --install`
* **Python 3.11 or 3.12**: `brew install python@3.11` *(recommended for MediaPipe wheels)*
* **OBS Studio 30+** *(only needed if you want Virtual Camera output in calls)*: `brew install --cask obs`

### 1. Install & Build the App
```bash
git clone https://github.com/ahmetkarakoch/sillygoose.git
cd sillygoose
chmod +x setup.sh
./setup.sh
```
This installs dependencies into `~/Library/Application Support/MemeTracker/venv` and builds `/Applications/Meme Tracker.app`. Once built, the app is self-contained—you can move or delete the cloned folder if you like.

### 2. One-Time Virtual Camera Activation (macOS)
macOS requires virtual camera extensions to be signed by an Apple Developer ID, so Meme Tracker streams through OBS's Camera Extension (OBS does **not** need to stay open):

1. Open **OBS Studio** once, click **Start Virtual Camera**, then click **Stop Virtual Camera**, and quit OBS.
2. Open **System Settings → General → Login Items & Extensions → Camera Extensions** and toggle **OBS** **ON**.
3. Launch **Meme Tracker** from **Applications** or Spotlight and allow Camera access when prompted.
4. In Zoom / Discord / Google Meet / FaceTime, pick **`OBS Virtual Camera`** as your camera.

---

## Training Your Own Memes

1. Open the dashboard (**Meme Tracker menu bar icon → Open Studio Dashboard**).
2. Enter a **Meme Name** and upload an image (or choose an emoji).
3. Make the facial expression, hand sign, or raised-arms pose and click **Capture Expression (1.5s)**.
4. Set **Required Accuracy** (default `78%`; raise to `82–90%` if talking triggers it, or watch the **Live Match %** bar while speaking to dial it in).
5. Click **Save Meme & Expression**.

---

## Running Without the Mac App (Windows / Linux / Manual)

The core engine (`backend/tracker.py` + `frontend/`) is standard Python + WebSockets:
```bash
python3.11 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
python3 backend/tracker.py
```
Then open `http://127.0.0.1:18420/index.html`.
* **Windows:** Install OBS Studio 30+ once so `pyvirtualcam` can write to OBS Virtual Camera.
* **Linux:** Install `v4l2loopback` for virtual camera output.
