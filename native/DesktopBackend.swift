import AppKit
import Carbon.HIToolbox
import Foundation
import SwiftUI

// All view state and Accessibility calls are managed on the main thread.
struct DictationEntry: Codable, Identifiable {
    let id: UUID
    let date: Date
    let text: String
    let engineSeconds: Double
    let refinementSeconds: Double?
    let refinementWarning: String?
    let refinementModel: String?
    let refinementAttempts: Int?
    var wordCount: Int { text.split(whereSeparator: { $0.isWhitespace }).count }
    var totalSeconds: Double { engineSeconds + (refinementSeconds ?? 0) }
}

enum DictationPhase: String {
    case starting = "Starting engine"
    case ready = "Ready to dictate"
    case recording = "Listening"
    case finishing = "Finishing recording"
    case transcribing = "Transcribing"
    case refining = "Refining text"
    case unavailable = "Engine unavailable"
    var busy: Bool { [.recording, .finishing, .transcribing, .refining].contains(self) }
}

struct DictationFeedback {
    let title: String
    let detail: String
    let warning: Bool
}

final class DesktopBackend: ObservableObject {
    @Published private(set) var phase: DictationPhase = .starting
    @Published private(set) var status = "Starting the local Python engine…"
    @Published private(set) var shortcutAvailable = false
    @Published private(set) var entries: [DictationEntry] = []
    @Published private(set) var latest: DictationEntry?
    @Published private(set) var recordingStartedAt: Date?
    private(set) var feedback: DictationFeedback?
    @Published var model: String {
        didSet { defaults.set(model, forKey: "speechModel") }
    }
    @Published var vocabulary: String {
        didSet { defaults.set(vocabulary, forKey: "vocabulary") }
    }
    @Published var refine: Bool {
        didSet { defaults.set(refine, forKey: "refine") }
    }
    @Published var refinementModel: String {
        didSet { defaults.set(refinementModel, forKey: "refinementModel") }
    }
    @Published var autoPaste: Bool {
        didSet { defaults.set(autoPaste, forKey: "autoPaste") }
    }
    @Published var saveHistory: Bool {
        didSet { defaults.set(saveHistory, forKey: "saveHistory") }
    }
    @Published var showIndicator: Bool {
        didSet {
            defaults.set(showIndicator, forKey: "showIndicator")
            onStateChange?()
        }
    }
    @Published var openDashboardOnLaunch: Bool {
        didSet { defaults.set(openDashboardOnLaunch, forKey: "openDashboardOnLaunch") }
    }

    private let defaults = UserDefaults.standard
    private var process: Process?
    private var input: FileHandle?
    private var output: FileHandle?
    private var incoming = Data()
    private var targetStatus = "manual"
    private var hotkey: EventHotKeyRef?
    private var handler: EventHandlerRef?
    private let inserter = TextInserter()
    var onStateChange: (() -> Void)?
    var packaged: Bool {
        guard let resources = Bundle.main.resourceURL else { return false }
        return FileManager.default.fileExists(atPath: resources.appendingPathComponent("PythonRuntime/bin/python3.13").path)
    }

    init() {
        let stored = UserDefaults.standard.string(forKey: "speechModel")
        model = stored == "mlx-community/whisper-tiny" ? stored! : "mlx-community/whisper-small-mlx"
        vocabulary = UserDefaults.standard.string(forKey: "vocabulary") ?? ""
        refine = UserDefaults.standard.object(forKey: "refine") as? Bool ?? true
        refinementModel = UserDefaults.standard.string(forKey: "refinementModel") == "qwen3:1.7b"
            ? "qwen3:1.7b" : "qwen3:4b"
        autoPaste = UserDefaults.standard.object(forKey: "autoPaste") as? Bool ?? true
        saveHistory = UserDefaults.standard.object(forKey: "saveHistory") as? Bool ?? true
        showIndicator = UserDefaults.standard.object(forKey: "showIndicator") as? Bool ?? true
        openDashboardOnLaunch = UserDefaults.standard.object(forKey: "openDashboardOnLaunch") as? Bool ?? true
        if let stored = defaults.data(forKey: "history"),
           let decoded = try? JSONDecoder().decode([DictationEntry].self, from: stored) {
            entries = Array(decoded.prefix(250))
        }
    }

    func setPhase(_ next: DictationPhase, _ message: String, feedback: DictationFeedback? = nil) {
        phase = next
        status = message
        self.feedback = feedback
        if next != .recording { recordingStartedAt = nil }
        onStateChange?()
    }

    func startEngine() {
        guard process == nil else { return }
        setPhase(.starting, "Starting the local Python engine…")
        // Development builds use the project environment. Packaged builds
        // carry an isolated Python runtime inside Contents/Resources.
        let project = Bundle.main.bundleURL.deletingLastPathComponent().deletingLastPathComponent()
        let runtime = Bundle.main.resourceURL?.appendingPathComponent("PythonRuntime")
        let python = packaged ? runtime!.appendingPathComponent("bin/python3.13") : project.appendingPathComponent(".venv313/bin/python")
        guard FileManager.default.isExecutableFile(atPath: python.path) else {
            setPhase(.unavailable, "Python environment not found. Keep the app in the project build folder.")
            return
        }
        let child = Process()
        child.executableURL = python
        child.arguments = packaged ? ["-s", "-P", "-B", "-u", "-m", "dictation.desktop_worker"] : ["-u", "-m", "dictation.desktop_worker"]
        child.currentDirectoryURL = packaged ? Bundle.main.resourceURL : project
        var environment = ProcessInfo.processInfo.environment
        environment["HF_HUB_OFFLINE"] = "1"
        environment["HF_HUB_DISABLE_TELEMETRY"] = "1"
        environment["PYTHONPATH"] = nil
        environment["PYTHONHOME"] = packaged ? runtime!.path : nil
        environment["PYTHONNOUSERSITE"] = "1"
        environment["PYTHONDONTWRITEBYTECODE"] = "1"
        // Numba's compiled cache must not modify the signed app bundle.
        environment["NUMBA_CACHE_DIR"] = FileManager.default.homeDirectoryForCurrentUser
            .appendingPathComponent("Library/Caches/local.dictation.voicedock/numba").path
        environment["PATH"] = "/usr/bin:/bin:/usr/sbin:/sbin:/opt/homebrew/bin:/usr/local/bin"
        child.environment = environment
        let stdin = Pipe()
        let stdout = Pipe()
        child.standardInput = stdin
        child.standardOutput = stdout
        // Protocol messages are separate; don't retain potentially sensitive logs.
        child.standardError = FileHandle.nullDevice
        input = stdin.fileHandleForWriting
        let reader = stdout.fileHandleForReading
        output = reader
        incoming = Data()
        process = child
        reader.readabilityHandler = { [weak self, weak child] handle in
            let bytes = handle.availableData
            if bytes.isEmpty { handle.readabilityHandler = nil }
            DispatchQueue.main.async {
                guard let self, let child, self.process === child else { return }
                self.consume(bytes)
            }
        }
        child.terminationHandler = { [weak self, weak child] _ in
            DispatchQueue.main.async {
                guard let self, let child, self.process === child else { return }
                self.output?.readabilityHandler = nil
                self.output = nil
                self.input = nil
                self.process = nil
                let feedback = self.phase.busy
                    ? DictationFeedback(title: "Dictation interrupted", detail: "Engine stopped", warning: true) : nil
                self.setPhase(.unavailable, "The Python engine stopped. Use Restart engine to try again.", feedback: feedback)
            }
        }
        do {
            try child.run()
        } catch {
            output?.readabilityHandler = nil
            output = nil
            input = nil
            process = nil
            setPhase(.unavailable, "Could not start Python: \(error.localizedDescription)")
        }
    }

    private func consume(_ bytes: Data) {
        incoming.append(bytes)
        while let newline = incoming.firstIndex(of: 10) {
            let line = incoming.prefix(upTo: newline)
            incoming.removeSubrange(...newline)
            if let object = try? JSONSerialization.jsonObject(with: Data(line)) as? [String: Any] {
                receive(object)
            }
        }
        if incoming.count > 1_000_000 { incoming.removeAll() }
    }

    private func receive(_ event: [String: Any]) {
        switch event["event"] as? String {
        case "ready": setPhase(.ready, "Press the shortcut in any app, or record here.")
        case "recording":
            if phase == .recording {
                recordingStartedAt = Date()
                setPhase(.recording, "Speak naturally. Press the shortcut again to finish.")
            }
        case "transcribing": setPhase(.transcribing, "Whisper is turning your voice into text.")
        case "refining": setPhase(.refining, "Qwen is editing the transcript locally.")
        case "error":
            targetStatus = "manual"
            setPhase(.ready, event["message"] as? String ?? "Dictation failed.",
                     feedback: DictationFeedback(title: "Dictation failed", detail: "Check VoiceDock for details", warning: true))
        case "result": finish(event)
        default: break
        }
    }

    private func send(_ message: [String: Any]) -> Bool {
        guard let input, process?.isRunning == true,
              var data = try? JSONSerialization.data(withJSONObject: message) else { return false }
        data.append(10)
        do { try input.write(contentsOf: data); return true }
        catch { setPhase(.unavailable, "Couldn't communicate with Python."); return false }
    }

    func toggle(global: Bool = false) {
        if phase == .recording {
            if send(["action": "stop"]) { setPhase(.finishing, "Finishing the recording…") }
            return
        }
        guard phase == .ready else { return }
        let external = NSWorkspace.shared.frontmostApplication?.processIdentifier != ProcessInfo.processInfo.processIdentifier
        targetStatus = global && autoPaste && external ? inserter.capture() : "manual"
        if send(["action": "start", "model": model, "refine": refine,
                 "refinement_model": refinementModel, "vocabulary": vocabulary]) {
            setPhase(.recording, "Opening the microphone…")
        }
    }

    private func finish(_ message: [String: Any]) {
        let text = (message["text"] as? String ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        defer { targetStatus = "manual" }
        guard !text.isEmpty else {
            setPhase(.ready, "No speech was recognized. Try again.",
                     feedback: DictationFeedback(title: "No speech recognized", detail: "Try recording again", warning: true))
            return
        }
        let entry = DictationEntry(id: UUID(), date: Date(), text: text,
                                   engineSeconds: message["engine_seconds"] as? Double ?? 0,
                                   refinementSeconds: message["refinement_seconds"] as? Double,
                                   refinementWarning: message["warning"] as? String,
                                   refinementModel: message["refinement_model"] as? String,
                                   refinementAttempts: message["refinement_attempts"] as? Int)
        latest = entry
        if saveHistory {
            entries.insert(entry, at: 0)
            entries = Array(entries.prefix(250))
            persist()
        }
        var outcome = "Copied to clipboard."
        var feedbackTitle = "Copied to clipboard"
        var feedbackWarning = false
        if targetStatus == "captured" {
            let result = inserter.insert(text, deadline: Date().timeIntervalSince1970 + 3)
            switch result {
            case "inserted":
                outcome = "Inserted into the original field."
                feedbackTitle = "Text inserted"
            case "paste_sent":
                outcome = "Paste shortcut sent; text is also on the clipboard."
                feedbackTitle = "Paste shortcut sent"
            case "uncertain":
                outcome = "Insertion uncertain. Check the original field before pasting again."
                feedbackTitle = "Check the original field"
                feedbackWarning = true
            default:
                if copy(text) {
                    outcome = "Focus changed or insertion unavailable. Copied to clipboard."
                } else {
                    outcome = "Couldn't copy; use the transcript's Copy button."
                    feedbackTitle = "Copy unavailable"
                    feedbackWarning = true
                }
            }
        } else if !copy(text) {
            outcome = "Couldn't copy; use the transcript's Copy button."
            feedbackTitle = "Copy unavailable"
            feedbackWarning = true
        }
        var feedbackDetail = "\(entry.wordCount) words · \(String(format: "%.1f", entry.totalSeconds))s processing"
        if let warning = message["warning"] as? String {
            outcome += " Refinement skipped: \(warning)"
            feedbackDetail = "Refinement skipped · raw transcript preserved"
            feedbackWarning = true
        }
        setPhase(.ready, outcome, feedback: DictationFeedback(title: feedbackTitle, detail: feedbackDetail, warning: feedbackWarning))
    }

    @discardableResult
    func copy(_ text: String) -> Bool {
        NSPasteboard.general.clearContents()
        return NSPasteboard.general.setString(text, forType: .string)
    }

    func authorize() {
        let result = inserter.authorize()
        status = result == "authorized" ? "Accessibility permission granted." : "Enable VoiceDock in System Settings › Privacy & Security › Accessibility."
    }

    func registerShortcut() {
        var event = EventTypeSpec(eventClass: OSType(kEventClassKeyboard), eventKind: UInt32(kEventHotKeyReleased))
        let target = GetApplicationEventTarget()
        let context = Unmanaged.passUnretained(self).toOpaque()
        let install = InstallEventHandler(target, { _, _, pointer in
            guard let pointer else { return noErr }
            let backend = Unmanaged<DesktopBackend>.fromOpaque(pointer).takeUnretainedValue()
            backend.toggle(global: true)
            return noErr
        }, 1, &event, context, &handler)
        guard install == noErr else { return }
        let id = EventHotKeyID(signature: OSType(0x56444F43), id: 1)
        shortcutAvailable = RegisterEventHotKey(UInt32(kVK_Space), UInt32(controlKey | shiftKey),
                                                  id, target, UInt32(kEventHotKeyExclusive), &hotkey) == noErr
    }

    private func persist() {
        if let data = try? JSONEncoder().encode(entries) { defaults.set(data, forKey: "history") }
    }

    func remove(_ id: UUID) {
        entries.removeAll { $0.id == id }
        if latest?.id == id { latest = nil }
        persist()
    }

    func clearHistory() {
        entries = []
        latest = nil
        defaults.removeObject(forKey: "history")
    }

    func shutdown() {
        if let hotkey { UnregisterEventHotKey(hotkey) }
        if let handler { RemoveEventHandler(handler) }
        output?.readabilityHandler = nil
        try? input?.close()
        if process?.isRunning == true { process?.terminate() }
    }
}
