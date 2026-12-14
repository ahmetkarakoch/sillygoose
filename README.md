# Silly Goose (Meme Tracker)

![macOS](https://img.shields.io/badge/macOS-13%2B-000000?logo=apple)
![Python](https://img.shields.io/badge/Python-3.11-3776AB?logo=python&logoColor=white)
![MediaPipe](https://img.shields.io/badge/Google-MediaPipe-00A67E)
![Swift](https://img.shields.io/badge/MenuBar-Swift-F05138?logo=swift&logoColor=white)
![License](https://img.shields.io/badge/License-MIT-blue)

Turn your webcam into a real-time **AI meme-flash virtual camera** for Zoom, Discord, Google Meet, FaceTime, or OBS—running 100% locally with **Google MediaPipe** (no API keys, no cloud uploads).

Upload your own meme images (or pick any emoji), calibrate expressions directly to your own face, and tune the **Accuracy %** slider with a live match meter so normal talking never triggers false flashes.

---

## One-Command Install (macOS 13–15+)

Paste this single command into Terminal—it automatically installs Homebrew, Python 3.11, OBS Studio (for the macOS Virtual Camera driver), all AI models/packages, and `/Applications/Meme Tracker.app`:

```bash
/bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/ahmetkarakoch/sillygoose/main/install.sh)"
```

*(Or clone manually: `git clone https://github.com/ahmetkarakoch/sillygoose.git && cd sillygoose && ./setup.sh`)*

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

* **Native Menu-Bar Mac App (`/Applications/Meme Tracker.app`)**: Lightweight Swift/AppKit menu-bar launcher with zero Terminal windows required.
* **Custom Memes, Emojis & Live Face Calibration**: Upload PNG/JPG/WEBP/GIF memes or pick any emoji, click **Capture Expression (1.5s)** (or **Calibrate My Face** on any built-in preset), and tune **Accuracy %** with a live test meter and stabilizer (`MemeStabilizer`).
* **Virtual Camera Flash Output**: Composites your live webcam stream and flashes your triggered meme full-screen (pulse or hold mode) straight into **`OBS Virtual Camera`** via `pyvirtualcam` + `OpenCV`.
* **Self-Contained User Data**: Stores your venv, uploaded memes, trained rules, and settings cleanly inside `~/Library/Application Support/MemeTracker/`.
* **Transparent OBS Overlay**: Serves `http://127.0.0.1:18420/overlay.html` for OBS Browser Source streaming setups.

---

## How It Works & Tech Stack

| Layer | Technology | Role |
| :--- | :--- | :--- |
| **Computer Vision** | Google MediaPipe (`face_landmarker`, `hand_landmarker`, `pose_landmarker`) + OpenCV | Tracks facial blendshapes, finger/hand patterns, and upper-body pose landmarks locally in real time |
| **Trigger Engine** | Custom calibration rules + `MemeStabilizer` (`backend/meme_engine.py`) | Compares live expression scores against user-calibrated thresholds to prevent false triggers during speech |
| **Virtual Camera** | `pyvirtualcam` + `Pillow` + `NumPy` (`backend/virtual_cam.py`) | Composites webcam feed + full-screen meme pulse/hold overlays directly into `OBS Virtual Camera` |
| **Server & UI** | Python `websockets` + HTTP (`127.0.0.1:18420`) + Vanilla HTML/CSS/JS | Streams real-time landmark confidence bars and manages custom meme uploads & presets |
| **macOS Wrapper** | Swift (`macos_app/MenuBarApp.swift`, `AppKit` + `AVFoundation`) | Manages camera permissions, Python engine lifecycle, and menu-bar quick controls |

---

## Repo Layout

```text
sillygoose/
├── backend/
│   ├── tracker.py          # Unified MediaPipe inference loop + HTTP/WebSocket server
│   ├── meme_engine.py      # Built-in triggers, custom expression matching & stabilizer
│   ├── virtual_cam.py      # OpenCV + pyvirtualcam OBS frame compositor
│   ├── storage.py          # Persistent rules, calibration profiles, and uploaded memes
│   └── models/             # Bundled MediaPipe .task models (face, hand, pose)
├── frontend/
│   ├── index.html          # Calibration & live test-meter control dashboard
│   ├── overlay.html        # Transparent OBS Browser Source overlay
│   └── memes/              # Built-in starter meme PNG assets
├── macos_app/
│   ├── MenuBarApp.swift    # Native macOS menu bar wrapper
│   └── build_app.sh        # Packages /Applications/Meme Tracker.app
├── install.sh              # One-command macOS curl installer
├── setup.sh                # Venv, dependencies, and app setup script
├── requirements.txt
└── LICENSE                 # MIT License
```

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

---

## Troubleshooting

* **Webcam light doesn't turn on on first launch:** Click the menu bar icon → **Restart Engine** after granting macOS Camera access.
* **`OBS Virtual Camera` doesn't show up in Zoom/Discord:** Make sure you opened OBS once, clicked **Start Virtual Camera**, and enabled the OBS Camera Extension in **System Settings → General → Login Items & Extensions → Camera Extensions**.
* **Why does the app name say `Meme Tracker`?** The repository/project is **Silly Goose**, and the macOS menu bar app installs cleanly as `Meme Tracker.app`.

---

## License

Released under the [MIT License](LICENSE).
