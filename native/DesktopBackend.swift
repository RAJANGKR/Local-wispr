import AppKit
import Carbon.HIToolbox
import Foundation
import Security
import UniformTypeIdentifiers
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
    let rawText: String?
    let language: String?
    let refinementProvider: String?
    let fallbackReason: String?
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
    @Published private(set) var preview = ""
    private var closeTimer: DispatchWorkItem?
    @Published var vocabulary: String {
        didSet { defaults.set(vocabulary, forKey: "vocabulary") }
    }
    @Published var refine: Bool {
        didSet { defaults.set(refine, forKey: "refine") }
    }
    @Published var refinementModel: String {
        didSet { defaults.set(refinementModel, forKey: "refinementModel") }
    }
    @Published var provider: String {
        didSet { defaults.set(provider, forKey: "refinementProvider") }
    }
    @Published var geminiModel: String {
        didSet {
            defaults.set(geminiModel, forKey: "geminiModel")
            if geminiModel != oldValue {
                geminiTestSucceeded = nil
                geminiStatus = hasGeminiKey ? "Model changed. Test the connection again." : "Save your API key first."
            }
        }
    }
    @Published var language: String {
        didSet { defaults.set(language, forKey: "speechLanguage") }
    }
    @Published var writingStyle: String {
        didSet { defaults.set(writingStyle, forKey: "writingStyle") }
    }
    @Published private(set) var geminiStatus = "Save your API key, then test the connection."
    @Published private(set) var testingGemini = false
    @Published private(set) var geminiTestSucceeded: Bool?
    @Published private(set) var hasGeminiKey = false
    @Published private(set) var activeRefinementProvider = "local"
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
    @Published private(set) var insertionStatus = ""

    var onStateChange: (() -> Void)?
    var cloudEnabled: Bool { refine && provider == "gemini" }
    var packaged: Bool {
        guard let resources = Bundle.main.resourceURL else { return false }
        return FileManager.default.fileExists(atPath: resources.appendingPathComponent("PythonRuntime/bin/python3.13").path)
    }

    init() {
        vocabulary = UserDefaults.standard.string(forKey: "vocabulary") ?? ""
        refine = UserDefaults.standard.object(forKey: "refine") as? Bool ?? true
        refinementModel = UserDefaults.standard.string(forKey: "refinementModel") == "qwen3:1.7b"
            ? "qwen3:1.7b" : "qwen3:4b"
        provider = UserDefaults.standard.string(forKey: "refinementProvider") == "gemini" ? "gemini" : "local"
        geminiModel = UserDefaults.standard.string(forKey: "geminiModel") ?? "gemini-3.5-flash-lite"
        let savedLanguage = UserDefaults.standard.string(forKey: "speechLanguage") ?? "auto"
        language = ["auto", "en", "hi", "mr"].contains(savedLanguage) ? savedLanguage : "auto"
        let savedStyle = UserDefaults.standard.string(forKey: "writingStyle") ?? "clean"
        writingStyle = ["clean", "professional", "structured"].contains(savedStyle) ? savedStyle : "clean"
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
        closeTimer?.cancel()
        closeTimer = nil
        if next == .finishing {
            let timer = DispatchWorkItem { [weak self] in
                guard let self, self.phase == .finishing else { return }
                self.cancelSession("Microphone did not close in time. Restarting…")
            }
            closeTimer = timer
            DispatchQueue.main.asyncAfter(deadline: .now() + 10, execute: timer)
        }
        if next != .recording { preview = "" }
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
                if self.testingGemini {
                    self.testingGemini = false
                    self.geminiTestSucceeded = false
                    self.geminiStatus = "Engine stopped during the connection test."
                }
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
        case "preview":
            if phase == .recording, let text = event["text"] as? String {
                preview = text
                onStateChange?()
            }
        case "transcribing": setPhase(.transcribing, "TinyASR is finalizing the transcript locally.")
        case "refining":
            activeRefinementProvider = event["provider"] as? String ?? "local"
            setPhase(.refining, activeRefinementProvider == "gemini"
                     ? "Gemini is editing the transcript online." : "Qwen is editing the transcript locally.")
        case "gemini_test":
            testingGemini = false
            geminiTestSucceeded = event["ok"] as? Bool ?? false
            geminiStatus = event["message"] as? String ?? "Connection test finished."
            onStateChange?()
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

    func cancelSession(_ reason: String = "Dictation discarded. Restarting…") {
        guard phase.busy, let child = process else { return }
        targetStatus = "manual"
        output?.readabilityHandler = nil
        process = nil  // Ignore every queued event from the cancelled worker.
        try? input?.close()
        input = nil
        output = nil
        setPhase(.starting, reason)
        child.terminationHandler = { [weak self] _ in
            DispatchQueue.main.async { self?.startEngine() }
        }
        if child.isRunning {
            child.terminate()
            DispatchQueue.main.asyncAfter(deadline: .now() + 2) {
                if child.isRunning { kill(child.processIdentifier, SIGKILL) }
            }
        } else { startEngine() }
    }

    func toggle(global: Bool = false) {
        if phase == .recording {
            if send(["action": "stop"]) { setPhase(.finishing, "Finishing the recording…") }
            return
        }
        guard phase == .ready, !testingGemini else { return }
        let external = NSWorkspace.shared.frontmostApplication?.processIdentifier != ProcessInfo.processInfo.processIdentifier
        targetStatus = global && autoPaste && external ? inserter.capture() : "manual"
        var request: [String: Any] = ["action": "start", "model": "tinyasr", "refine": refine,
                                      "refinement_model": refinementModel, "vocabulary": vocabulary,
                                      "provider": provider, "language": language, "style": writingStyle,
                                      "gemini_model": geminiModel.trimmingCharacters(in: .whitespacesAndNewlines)]
        // Only an explicitly selected cloud provider gets the key; send over
        // the private child-process pipe, never via arguments or preferences.
        if cloudEnabled {
            request["gemini_key"] = GeminiCredentials.load().0 ?? ""
        }
        if send(request) {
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
                                   refinementAttempts: message["refinement_attempts"] as? Int,
                                   rawText: message["raw_text"] as? String,
                                   language: message["language"] as? String,
                                   refinementProvider: message["refinement_provider"] as? String,
                                   fallbackReason: message["fallback_reason"] as? String)
        latest = entry
        if saveHistory {
            entries.insert(entry, at: 0)
            entries = Array(entries.prefix(250))
            persist()
        }
        var outcome = "Copied to clipboard."
        var feedbackTitle = "Copied to clipboard"
        var feedbackWarning = false
        var pasteReason = targetStatus
        if targetStatus == "captured" {
            let result = inserter.insert(text, deadline: Date().timeIntervalSince1970 + 3)
            pasteReason = result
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
        if feedbackTitle == "Copied to clipboard", pasteReason != "manual" {
            let reason = TextInserter.explanation(pasteReason)
            outcome = "Copied to clipboard. " + reason
            feedbackDetail = reason
            feedbackWarning = true
        }
        if let fallback = entry.fallbackReason {
            outcome += " Gemini unavailable: \(fallback)"
            if entry.refinementProvider == "local" {
                outcome += " Refined locally instead."
                if !feedbackWarning { feedbackDetail = "Gemini unavailable · local Qwen used" }
                feedbackWarning = true
            }
        }
        if let warning = message["warning"] as? String {
            outcome += " Refinement skipped: \(warning)"
            if !feedbackWarning { feedbackDetail = "Refinement skipped · raw transcript preserved" }
            feedbackWarning = true
        }
        setPhase(.ready, outcome, feedback: DictationFeedback(title: feedbackTitle, detail: feedbackDetail, warning: feedbackWarning))
    }

    func refreshGeminiKey() {
        let (key, status) = GeminiCredentials.load()
        hasGeminiKey = key != nil
        geminiStatus = hasGeminiKey ? "API key saved in macOS Keychain." :
            status == errSecItemNotFound ? "No API key saved." : "API key unavailable. Save a valid key or unlock Keychain."
        geminiTestSucceeded = nil
    }

    func saveGeminiKey(_ draft: String) -> Bool {
        let key = draft.trimmingCharacters(in: .whitespacesAndNewlines)
        guard GeminiCredentials.valid(key) else {
            geminiStatus = "Enter a valid API key."
            geminiTestSucceeded = false
            return false
        }
        let result = GeminiCredentials.save(key)
        if result == errSecSuccess {
            hasGeminiKey = true
            geminiStatus = "API key saved securely. Test the connection before dictating."
            geminiTestSucceeded = nil
            return true
        }
        geminiStatus = "Could not save key to macOS Keychain (\(result))."
        geminiTestSucceeded = false
        return false
    }

    func removeGeminiKey() {
        let result = GeminiCredentials.remove()
        if result == errSecSuccess {
            hasGeminiKey = false
            provider = "local"
            geminiStatus = "API key removed. Local refinement selected."
            geminiTestSucceeded = nil
        } else {
            geminiStatus = "Could not remove the key from Keychain (\(result))."
            geminiTestSucceeded = false
        }
    }

    func testGemini() {
        guard phase == .ready, !testingGemini else { return }
        guard let key = GeminiCredentials.load().0 else {
            hasGeminiKey = false
            geminiStatus = "Save an API key first."
            geminiTestSucceeded = false
            return
        }
        testingGemini = true
        geminiStatus = "Testing Gemini with a short sample (no dictation sent)…"
        geminiTestSucceeded = nil
        onStateChange?()
        if !send(["action": "test_gemini", "gemini_model": geminiModel.trimmingCharacters(in: .whitespacesAndNewlines), "gemini_key": key]) {
            testingGemini = false
            geminiStatus = "The Python engine is unavailable."
            geminiTestSucceeded = false
            onStateChange?()
        }
    }

    func exportHistory() {
        guard !entries.isEmpty else { return }
        let panel = NSSavePanel()
        panel.nameFieldStringValue = "VoiceDock-history.txt"
        panel.allowedContentTypes = [.plainText]
        let formatter = ISO8601DateFormatter()
        let content = entries.map { "\(formatter.string(from: $0.date))\n\($0.text)" }.joined(separator: "\n\n")
        guard panel.runModal() == .OK, let url = panel.url else { return }
        do {
            try content.write(to: url, atomically: true, encoding: .utf8)
            status = "History exported."
        } catch {
            status = "Unable to export history."
        }
    }

    @discardableResult
    func copy(_ text: String) -> Bool {
        NSPasteboard.general.clearContents()
        return NSPasteboard.general.setString(text, forType: .string)
    }

    func authorize() {
        let result = inserter.authorize()
        insertionStatus = result == "authorized" ? "Accessibility permission granted." : "Enable VoiceDock in System Settings › Privacy & Security › Accessibility."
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
