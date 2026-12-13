/**
 * Shared WebSocket client and flicker-free meme renderer for Meme Tracker.
 */

export function connectTracker({ onData, onStatus }) {
    const wsProtocol = window.location.protocol === "https:" ? "wss:" : "ws:";
    const host = window.location.host || "127.0.0.1:18420";
    const wsUrl = `${wsProtocol}//${host}/ws`;

    let ws = null;
    let reconnectTimer = null;

    function send(payload) {
        if (ws && ws.readyState === WebSocket.OPEN) {
            ws.send(JSON.stringify(payload));
        }
    }

    function connect() {
        ws = new WebSocket(wsUrl);

        ws.onopen = () => {
            if (onStatus) onStatus(true);
        };

        ws.onmessage = (event) => {
            try {
                const data = JSON.parse(event.data);
                if (onData) onData(data);
            } catch (err) {
                console.error("Invalid tracker payload:", err);
            }
        };

        ws.onclose = () => {
            if (onStatus) onStatus(false);
            clearTimeout(reconnectTimer);
            reconnectTimer = setTimeout(connect, 1000);
        };
    }

    connect();

    return {
        sendConfig(config) {
            send({ type: "config", ...config });
        },
        sendVirtualCamConfig(config) {
            send({ type: "virtual_cam_config", ...config });
        },
        selectCamera(index) {
            send({ type: "select_camera", index });
        },
        startCapture(frames = 12, target = null) {
            send({ type: "start_capture", frames, target });
        },
        sendPreviewOptions(options) {
            send({ type: "preview_options", ...options });
        },
        registerMeme(payload) {
            send({ type: "register_meme", ...payload });
        },
        updateRule(payload) {
            send({ type: "update_rule", ...payload });
        },
        deleteRule(id) {
            send({ type: "delete_rule", id });
        },
        togglePreset(id, enabled) {
            send({ type: "toggle_preset", id, enabled });
        },
        setAllPresets(enabled) {
            send({ type: "set_all_presets", enabled });
        },
        updatePreset(payload) {
            send({ type: "update_preset", ...payload });
        },
        resetPreset(id) {
            send({ type: "reset_preset", id });
        },
    };
}

/**
 * Updates a meme container only when the active meme ID changes (prevents image flicker).
 */
export function renderMeme(container, meme, state, { useOpacity = false } = {}) {
    const nextId = meme ? meme.id : null;

    if (!meme) {
        if (useOpacity) {
            container.style.opacity = "0";
        } else {
            container.style.display = "none";
        }
        state.currentId = null;
        return;
    }

    if (nextId !== state.currentId) {
        container.replaceChildren();
        if (meme.type === "emoji") {
            const span = document.createElement("span");
            span.className = "emoji-txt";
            span.textContent = meme.text;
            container.appendChild(span);
        } else {
            const img = document.createElement("img");
            img.className = "meme-img";
            img.src = meme.src;
            img.alt = meme.label;
            container.appendChild(img);
        }
        state.currentId = nextId;
    }

    if (useOpacity) {
        container.style.opacity = "1";
    } else {
        container.style.display = "block";
    }
}
