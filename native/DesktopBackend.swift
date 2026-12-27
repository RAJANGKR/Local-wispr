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

final class DesktopBackend: ObservableObject {
    @Published private(set) var phase: DictationPhase = .starting
    @Published private(set) var status = "Starting the local Python engine…"
    @Published private(set) var shortcutAvailable = false
    @Published private(set) var entries: [DictationEntry] = []
    @Published private(set) var latest: DictationEntry?
    @Published var model: String {
        didSet { defaults.set(model, forKey: "speechModel") }
    }
    @Published var refine: Bool {
        didSet { defaults.set(refine, forKey: "refine") }
    }
    @Published var autoPaste: Bool {
        didSet { defaults.set(autoPaste, forKey: "autoPaste") }
    }
    @Published var saveHistory: Bool {
        didSet { defaults.set(saveHistory, forKey: "saveHistory") }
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

    init() {
        let stored = UserDefaults.standard.string(forKey: "speechModel")
        model = stored == "mlx-community/whisper-tiny" ? stored! : "mlx-community/whisper-small-mlx"
        refine = UserDefaults.standard.object(forKey: "refine") as? Bool ?? true
        autoPaste = UserDefaults.standard.object(forKey: "autoPaste") as? Bool ?? true
        saveHistory = UserDefaults.standard.object(forKey: "saveHistory") as? Bool ?? true
        if let stored = defaults.data(forKey: "history"),
           let decoded = try? JSONDecoder().decode([DictationEntry].self, from: stored) {
            entries = Array(decoded.prefix(250))
        }
    }

    func setPhase(_ next: DictationPhase, _ message: String) {
        phase = next
        status = message
        onStateChange?()
    }

    func startEngine() {
        guard process == nil else { return }
        setPhase(.starting, "Starting the local Python engine…")
        // The development app lives in <project>/build/VoiceDock.app.
        let project = Bundle.main.bundleURL.deletingLastPathComponent().deletingLastPathComponent()
        let python = project.appendingPathComponent(".venv313/bin/python")
        guard FileManager.default.isExecutableFile(atPath: python.path) else {
            setPhase(.unavailable, "Python environment not found. Keep the app in the project build folder.")
            return
        }
        let child = Process()
        child.executableURL = python
        child.arguments = ["-u", "-m", "dictation.desktop_worker"]
        child.currentDirectoryURL = project
        var environment = ProcessInfo.processInfo.environment
        environment["HF_HUB_OFFLINE"] = "1"
        environment["PATH"] = "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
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
                self.setPhase(.unavailable, "The Python engine stopped. Use Restart engine to try again.")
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
            if phase != .finishing { setPhase(.recording, "Speak naturally. Press the shortcut again to finish.") }
        case "transcribing": setPhase(.transcribing, "Whisper is turning your voice into text.")
        case "refining": setPhase(.refining, "Qwen is editing the transcript locally.")
        case "error":
            targetStatus = "manual"
            setPhase(.ready, event["message"] as? String ?? "Dictation failed.")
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
        if send(["action": "start", "model": model, "refine": refine]) {
            setPhase(.recording, "Opening the microphone…")
        }
    }

    private func finish(_ message: [String: Any]) {
        let text = (message["text"] as? String ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        defer { targetStatus = "manual" }
        guard !text.isEmpty else { setPhase(.ready, "No speech was recognized. Try again."); return }
        let entry = DictationEntry(id: UUID(), date: Date(), text: text,
                                   engineSeconds: message["engine_seconds"] as? Double ?? 0,
                                   refinementSeconds: message["refinement_seconds"] as? Double)
        latest = entry
        if saveHistory {
            entries.insert(entry, at: 0)
            entries = Array(entries.prefix(250))
            persist()
        }
        var outcome = "Copied to clipboard."
        if targetStatus == "captured" {
            let result = inserter.insert(text, deadline: Date().timeIntervalSince1970 + 3)
            switch result {
            case "inserted": outcome = "Inserted into the original field."
            case "paste_sent": outcome = "Paste shortcut sent; text is also on the clipboard."
            case "uncertain": outcome = "Insertion uncertain. Check the original field before pasting again."
            default: outcome = copy(text) ? "Focus changed or insertion unavailable. Copied to clipboard." : "Couldn't copy; use the transcript's Copy button."
            }
        } else if !copy(text) {
            outcome = "Couldn't copy; use the transcript's Copy button."
        }
        if let warning = message["warning"] as? String {
            outcome += " Refinement skipped: \(warning)"
        }
        setPhase(.ready, outcome)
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
