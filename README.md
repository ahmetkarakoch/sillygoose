# Silly Goose (Meme Tracker)

Turn your webcam into a real-time **AI meme-flash virtual camera** for Zoom, Discord, Google Meet, FaceTime, or OBS—running 100% locally with **Google MediaPipe** (no API keys, no cloud uploads).

Upload your own meme images (or pick any emoji), calibrate expressions directly to your own face, and tune the **Accuracy %** slider with a live match meter so normal talking never triggers false flashes.

---

## One-Command Install (macOS 13–15+)

Paste this single command into Terminal—it automatically installs Homebrew, Python 3.11, OBS Studio (for the macOS Virtual Camera driver), all AI models/packages, and `/Applications/Meme Tracker.app`:

```bash
/bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/ahmetkarakoch/sillygoose/main/install.sh)"
```

*(Or if you prefer cloning manually: `git clone https://github.com/ahmetkarakoch/sillygoose.git && cd sillygoose && ./setup.sh`)*

### One-Time macOS Permissions (First Run Only)

1. **OBS Virtual Camera (only if not activated before):**
   * Open **OBS Studio** once → click **Start Virtual Camera** → click **Stop Virtual Camera** → quit OBS.
   * Go to **System Settings → General → Login Items & Extensions → Camera Extensions** and toggle **OBS** **ON**.
   *(After this one-time activation, OBS stays closed—Meme Tracker streams straight to `OBS Virtual Camera`.)*
2. **Camera Permission:**
   * Launch **Meme Tracker** from **Applications** or Spotlight.
   * Click **Allow** when macOS asks for Camera access, then click **Restart Engine** in the top-right menu bar icon once if the webcam light doesn't turn on immediately.
3. **Use in Calls:**
   * In Zoom, Discord, Google Meet, FaceTime, or Photo Booth, select **`OBS Virtual Camera`** as your camera.

---

## Features

* **Menu-Bar Mac App (`/Applications/Meme Tracker.app`)**: Runs cleanly in your menu bar with no Terminal window.
* **Custom Memes, Emojis & Face Calibration**: Upload PNG/JPG/WEBP/GIF memes or pick any emoji, click **Capture Expression (1.5s)** (or **Calibrate My Face** on any built-in preset), and tune **Accuracy %** with a live test meter.
* **Virtual Camera Flash Output**: Streams your normal webcam and flashes your meme full-screen (pulse or hold mode) into **`OBS Virtual Camera`**.
* **Self-Contained User Data**: Stores your venv, uploaded memes, trained rules, and settings in `~/Library/Application Support/MemeTracker/`.
* **Transparent OBS Overlay**: Also serves `http://127.0.0.1:18420/overlay.html` for OBS Browser Source users.

---

## Running Manually (Windows / Linux / Dev)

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
