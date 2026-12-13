import AVFoundation
import AppKit
import Foundation

final class AppDelegate: NSObject, NSApplicationDelegate {
    private var statusItem: NSStatusItem!
    private var statusMenuItem: NSMenuItem!
    private var trackerProcess: Process?
    private var logFileHandle: FileHandle?
    private var isQuitting = false

    private let port = 18420
    private let appSupportDir = URL(fileURLWithPath: NSHomeDirectory())
        .appendingPathComponent("Library/Application Support/MemeTracker")
    private let appLogPath = URL(fileURLWithPath: NSHomeDirectory())
        .appendingPathComponent("Library/Logs/MemeTracker/app.log")
    private let logPath = URL(fileURLWithPath: NSHomeDirectory())
        .appendingPathComponent("Library/Logs/MemeTracker/tracker.log")

    private var resourcesDir: URL {
        Bundle.main.resourceURL ?? URL(fileURLWithPath: Bundle.main.bundlePath)
    }

    private var venvDir: URL {
        appSupportDir.appendingPathComponent("venv")
    }

    private var venvPython: URL {
        venvDir.appendingPathComponent("bin/python3")
    }

    func applicationDidFinishLaunching(_ notification: Notification) {
        setupMenuBar()
        ensureDirectories()
        let authStatus = AVCaptureDevice.authorizationStatus(for: .video)
        logApp("applicationDidFinishLaunching authStatus=\(authStatus.rawValue)")
        handleInitialLaunchCameraCheck(authStatus: authStatus)
    }

    private func handleInitialLaunchCameraCheck(authStatus: AVAuthorizationStatus) {
        switch authStatus {
        case .authorized:
            bootstrapAndStart(openBrowserWhenReady: true)
        case .notDetermined:
            showOneTimePermissionDisclaimer()
            AVCaptureDevice.requestAccess(for: .video) { [weak self] granted in
                DispatchQueue.main.async {
                    self?.logApp("AVCaptureDevice.requestAccess granted=\(granted)")
                    self?.bootstrapAndStart(openBrowserWhenReady: true)
                }
            }
        case .denied, .restricted:
            updateStatus("Status: Camera permission denied")
            showCameraPermissionAlert()
            bootstrapAndStart(openBrowserWhenReady: true)
        @unknown default:
            bootstrapAndStart(openBrowserWhenReady: true)
        }
    }

    private func showOneTimePermissionDisclaimer() {
        NSApp.activate(ignoringOtherApps: true)
        let alert = NSAlert()
        alert.alertStyle = .informational
        alert.messageText = "One-Time Camera Setup"
        alert.informativeText = """
        macOS is about to ask for Camera permission for Meme Tracker.

        After clicking Allow, if your webcam light does not turn on right away, click the Meme Tracker icon in the top-right menu bar and select "Restart Engine" (or quit and reopen the app). You only need to do this once.
        """
        alert.addButton(withTitle: "Continue")
        alert.runModal()
    }

    private func logApp(_ message: String) {
        let line = "[\(ISO8601DateFormatter().string(from: Date()))] \(message)\n"
        if !FileManager.default.fileExists(atPath: appLogPath.path) {
            FileManager.default.createFile(atPath: appLogPath.path, contents: nil)
        }
        if let handle = try? FileHandle(forWritingTo: appLogPath) {
            handle.seekToEndOfFile()
            if let data = line.data(using: .utf8) {
                handle.write(data)
            }
            try? handle.close()
        }
    }

    func applicationWillTerminate(_ notification: Notification) {
        isQuitting = true
        stopEngine()
    }

    private func ensureDirectories() {
        try? FileManager.default.createDirectory(at: appSupportDir, withIntermediateDirectories: true)
        try? FileManager.default.createDirectory(
            at: appSupportDir.appendingPathComponent("memes"),
            withIntermediateDirectories: true
        )
        try? FileManager.default.createDirectory(
            at: logPath.deletingLastPathComponent(),
            withIntermediateDirectories: true
        )
    }

    private func setupMenuBar() {
        statusItem = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
        if let button = statusItem.button {
            if let img = NSImage(systemSymbolName: "theatermasks.fill", accessibilityDescription: "Meme Tracker") {
                img.isTemplate = true
                button.image = img
            } else {
                button.title = "🎭"
            }
        }

        let menu = NSMenu()
        statusMenuItem = NSMenuItem(title: "Status: Starting...", action: nil, keyEquivalent: "")
        statusMenuItem.isEnabled = false
        menu.addItem(statusMenuItem)
        menu.addItem(.separator())

        let openItem = NSMenuItem(title: "Open Studio Dashboard", action: #selector(openDashboard), keyEquivalent: "d")
        openItem.target = self
        menu.addItem(openItem)

        let copyItem = NSMenuItem(title: "Copy OBS Overlay URL", action: #selector(copyOverlayURL), keyEquivalent: "c")
        copyItem.target = self
        menu.addItem(copyItem)

        let dataItem = NSMenuItem(title: "Open Data Folder", action: #selector(openDataFolder), keyEquivalent: "f")
        dataItem.target = self
        menu.addItem(dataItem)

        let logItem = NSMenuItem(title: "Open Engine Log", action: #selector(openLogFile), keyEquivalent: "l")
        logItem.target = self
        menu.addItem(logItem)

        menu.addItem(.separator())

        let restartItem = NSMenuItem(title: "Restart Engine", action: #selector(restartEngine), keyEquivalent: "r")
        restartItem.target = self
        menu.addItem(restartItem)

        let quitItem = NSMenuItem(title: "Quit Meme Tracker", action: #selector(quitApp), keyEquivalent: "q")
        quitItem.target = self
        menu.addItem(quitItem)

        statusItem.menu = menu
    }

    private func ensureCameraAccessThenStart() {
        let authStatus = AVCaptureDevice.authorizationStatus(for: .video)
        switch authStatus {
        case .authorized:
            bootstrapAndStart(openBrowserWhenReady: true)
        case .notDetermined:
            updateStatus("Status: Requesting camera access...")
            NSApp.activate(ignoringOtherApps: true)
            AVCaptureDevice.requestAccess(for: .video) { [weak self] granted in
                DispatchQueue.main.async {
                    if granted {
                        self?.bootstrapAndStart(openBrowserWhenReady: true)
                    } else {
                        self?.updateStatus("Status: Camera permission denied")
                        self?.showCameraPermissionAlert()
                        self?.bootstrapAndStart(openBrowserWhenReady: true)
                    }
                }
            }
        case .denied, .restricted:
            updateStatus("Status: Camera permission denied")
            showCameraPermissionAlert()
            bootstrapAndStart(openBrowserWhenReady: true)
        @unknown default:
            bootstrapAndStart(openBrowserWhenReady: true)
        }
    }

    private func showCameraPermissionAlert() {
        NSApp.activate(ignoringOtherApps: true)
        let alert = NSAlert()
        alert.messageText = "Camera Access Needed"
        alert.informativeText = "Enable Meme Tracker under System Settings -> Privacy & Security -> Camera, then click Restart Engine from the menu bar."
        alert.addButton(withTitle: "Open System Settings")
        alert.addButton(withTitle: "Dismiss")
        if alert.runModal() == .alertFirstButtonReturn {
            if let url = URL(string: "x-apple.systempreferences:com.apple.preference.security?Privacy_Camera") {
                NSWorkspace.shared.open(url)
            }
        }
    }

    private func findCompatiblePython() -> String? {
        let candidates = [
            "/opt/homebrew/bin/python3.11",
            "/opt/homebrew/bin/python3.12",
            "/usr/local/bin/python3.11",
            "/usr/local/bin/python3.12",
            "/Library/Frameworks/Python.framework/Versions/3.11/bin/python3.11",
            "/Library/Frameworks/Python.framework/Versions/3.12/bin/python3.12",
            "/opt/homebrew/bin/python3",
            "/usr/local/bin/python3",
            "/usr/bin/python3",
        ]
        for path in candidates where FileManager.default.isExecutableFile(atPath: path) {
            return path
        }
        return nil
    }

    private func bootstrapAndStart(openBrowserWhenReady: Bool) {
        if FileManager.default.isExecutableFile(atPath: venvPython.path) {
            startEngine(openBrowserWhenReady: openBrowserWhenReady)
            return
        }

        guard let basePython = findCompatiblePython() else {
            updateStatus("Status: Python 3.11/3.12 not found")
            showBootstrapErrorAlert("Python 3.11 or 3.12 was not found. Install it (e.g. brew install python@3.11) or run setup.sh, then click Restart Engine.")
            return
        }

        let reqFile = resourcesDir.appendingPathComponent("requirements.txt")
        updateStatus("Status: First-run setup (installing AI packages)...")

        DispatchQueue.global(qos: .userInitiated).async { [weak self] in
            guard let self else { return }
            let setupProc = Process()
            setupProc.executableURL = URL(fileURLWithPath: "/bin/bash")
            setupProc.arguments = [
                "-lc",
                "\"\(basePython)\" -m venv \"\(self.venvDir.path)\" && \"\(self.venvPython.path)\" -m pip install --upgrade pip && \"\(self.venvPython.path)\" -m pip install -r \"\(reqFile.path)\"",
            ]
            FileManager.default.createFile(atPath: self.logPath.path, contents: nil)
            if let handle = try? FileHandle(forWritingTo: self.logPath) {
                setupProc.standardOutput = handle
                setupProc.standardError = handle
            }

            do {
                try setupProc.run()
                setupProc.waitUntilExit()
                DispatchQueue.main.async {
                    if setupProc.terminationStatus == 0 && FileManager.default.isExecutableFile(atPath: self.venvPython.path) {
                        self.startEngine(openBrowserWhenReady: openBrowserWhenReady)
                    } else {
                        self.updateStatus("Status: Setup failed (see Engine Log)")
                        self.showBootstrapErrorAlert("First-run Python setup failed. Check Open Engine Log for details.")
                    }
                }
            } catch {
                DispatchQueue.main.async {
                    self.updateStatus("Status: Setup error")
                    self.showBootstrapErrorAlert("Could not run first-time setup: \(error.localizedDescription)")
                }
            }
        }
    }

    private func showBootstrapErrorAlert(_ message: String) {
        NSApp.activate(ignoringOtherApps: true)
        let alert = NSAlert()
        alert.messageText = "Meme Tracker Setup"
        alert.informativeText = message
        alert.addButton(withTitle: "Open Engine Log")
        alert.addButton(withTitle: "Dismiss")
        if alert.runModal() == .alertFirstButtonReturn {
            openLogFile()
        }
    }

    private func stopStaleTrackerProcesses() {
        let killer = Process()
        killer.executableURL = URL(fileURLWithPath: "/bin/sh")
        killer.arguments = ["-c", "pgrep -f '[t]racker\\.py.*--port \(port)' | xargs kill 2>/dev/null || true"]
        try? killer.run()
        killer.waitUntilExit()
    }

    private func startEngine(openBrowserWhenReady: Bool) {
        stopEngine()
        stopStaleTrackerProcesses()

        ensureDirectories()
        FileManager.default.createFile(atPath: logPath.path, contents: nil)
        logFileHandle = try? FileHandle(forWritingTo: logPath)
        logFileHandle?.truncateFile(atOffset: 0)

        let trackerScript = resourcesDir.appendingPathComponent("backend/tracker.py")
        let process = Process()
        process.currentDirectoryURL = resourcesDir
        process.executableURL = venvPython
        process.arguments = [
            trackerScript.path,
            "--port", String(port),
            "--data-dir", appSupportDir.path,
        ]
        var env = ProcessInfo.processInfo.environment
        env["PYTHONUNBUFFERED"] = "1"
        process.environment = env
        if let logHandle = logFileHandle {
            process.standardOutput = logHandle
            process.standardError = logHandle
        }

        process.terminationHandler = { [weak self] proc in
            DispatchQueue.main.async {
                guard let self else { return }
                if !self.isQuitting && self.trackerProcess === proc {
                    self.updateStatus("Status: Stopped (exit \(proc.terminationStatus))")
                    self.trackerProcess = nil
                }
            }
        }

        do {
            try process.run()
            trackerProcess = process
            logApp("Started tracker.py pid=\(process.processIdentifier)")
            updateStatus("Status: Loading AI models...")
            waitForServerReady(openBrowser: openBrowserWhenReady)
        } catch {
            logApp("Failed to launch tracker.py: \(error.localizedDescription)")
            updateStatus("Status: Failed to launch engine")
        }
    }

    private func waitForServerReady(openBrowser: Bool) {
        DispatchQueue.global(qos: .utility).async { [weak self] in
            guard let self else { return }
            let url = URL(string: "http://127.0.0.1:\(self.port)/index.html")!
            for _ in 0..<120 {
                if self.trackerProcess?.isRunning != true {
                    return
                }
                var request = URLRequest(url: url)
                request.timeoutInterval = 0.5
                let sem = DispatchSemaphore(value: 0)
                var ready = false
                URLSession.shared.dataTask(with: request) { _, response, _ in
                    if let http = response as? HTTPURLResponse, http.statusCode == 200 {
                        ready = true
                    }
                    sem.signal()
                }.resume()
                sem.wait()

                if ready {
                    DispatchQueue.main.async {
                        self.updateStatus("Status: Live (Port \(self.port))")
                        if openBrowser {
                            self.openDashboard()
                        }
                    }
                    return
                }
                Thread.sleep(forTimeInterval: 0.5)
            }
            DispatchQueue.main.async {
                if self.trackerProcess?.isRunning == true {
                    self.updateStatus("Status: Startup slow (check Engine Log)")
                }
            }
        }
    }

    private func stopEngine() {
        if let proc = trackerProcess, proc.isRunning {
            proc.terminate()
            let deadline = Date().addingTimeInterval(2.5)
            while proc.isRunning && Date() < deadline {
                Thread.sleep(forTimeInterval: 0.05)
            }
            if proc.isRunning {
                kill(proc.processIdentifier, SIGKILL)
            }
        }
        trackerProcess = nil
        try? logFileHandle?.close()
        logFileHandle = nil
    }

    private func updateStatus(_ text: String) {
        statusMenuItem?.title = text
    }

    @objc private func openDashboard() {
        if let url = URL(string: "http://127.0.0.1:\(port)/index.html") {
            NSWorkspace.shared.open(url)
        }
    }

    @objc private func copyOverlayURL() {
        let pb = NSPasteboard.general
        pb.clearContents()
        pb.setString("http://127.0.0.1:\(port)/overlay.html", forType: .string)
    }

    @objc private func openDataFolder() {
        ensureDirectories()
        NSWorkspace.shared.open(appSupportDir)
    }

    @objc private func openLogFile() {
        NSWorkspace.shared.open(logPath)
    }

    @objc private func restartEngine() {
        logApp("Manual restartEngine triggered")
        bootstrapAndStart(openBrowserWhenReady: true)
    }

    @objc private func quitApp() {
        isQuitting = true
        stopEngine()
        NSApp.terminate(nil)
    }
}

let app = NSApplication.shared
let delegate = AppDelegate()
app.delegate = delegate
app.setActivationPolicy(.accessory)
app.run()
