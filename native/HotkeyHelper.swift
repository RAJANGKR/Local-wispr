// Register one system-wide shortcut, not a general keyboard monitor.
import AppKit
import Carbon.HIToolbox
import Foundation

func emit(_ message: String) {
    FileHandle.standardOutput.write(Data((message + "\n").utf8))
}

func fail(_ message: String, status: OSStatus) -> Never {
    FileHandle.standardError.write(Data(("\(message) (OSStatus \(status))\n").utf8))
    exit(1)
}

final class HotkeyDelegate: NSObject, NSApplicationDelegate {
    private var handler: EventHandlerRef?
    private var hotkey: EventHotKeyRef?
    private let inserter = TextInserter()

    func applicationDidFinishLaunching(_ notification: Notification) {
        // Register after AppKit has initialized the GUI event loop.
        var eventType = EventTypeSpec(
            eventClass: OSType(kEventClassKeyboard),
            eventKind: UInt32(kEventHotKeyReleased)
        )
        let target = GetApplicationEventTarget()
        let handlerStatus = InstallEventHandler(
            target,
            { _, _, _ in
                // Fire on release so holding the shortcut does not repeatedly toggle.
                emit("toggle")
                return noErr
            },
            1,
            &eventType,
            nil,
            &handler
        )
        guard handlerStatus == noErr else {
            fail("Cannot install keyboard event handler", status: handlerStatus)
        }

        let hotkeyID = EventHotKeyID(signature: OSType(0x4C444943), id: 1) // LDIC
        let registerStatus = RegisterEventHotKey(
            UInt32(kVK_Space),
            UInt32(controlKey | shiftKey),
            hotkeyID,
            target,
            UInt32(kEventHotKeyExclusive),
            &hotkey
        )
        guard registerStatus == noErr else {
            let reason = registerStatus == eventHotKeyExistsErr
                ? "Shortcut is already registered by another app"
                : "Could not register shortcut; run from your logged-in macOS desktop"
            fail(reason, status: registerStatus)
        }

        // Read commands on a worker thread; accessibility calls run on the UI thread.
        DispatchQueue.global().async { [weak self] in
            while let line = readLine() {
                DispatchQueue.main.sync {
                    self?.handleCommand(line)
                }
            }
            // EOF means the Python parent has exited.
            exit(0)
        }

        emit("ready")
    }

    private func handleCommand(_ line: String) {
        guard let data = line.data(using: .utf8),
              let payload = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
              let id = payload["id"] as? Int,
              let action = payload["action"] as? String,
              let deadline = payload["deadline"] as? Double
        else { return }

        var status = "expired"
        if Date().timeIntervalSince1970 <= deadline {
            switch action {
            case "authorize": status = inserter.authorize()
            case "capture": status = inserter.capture()
            case "insert":
                if let text = payload["text"] as? String, !text.isEmpty {
                    status = inserter.insert(text, deadline: deadline)
                } else {
                    status = "unsupported"
                }
            default: status = "unsupported"
            }
        }
        emit("reply\t\(id)\t\(status)")
    }

    func applicationWillTerminate(_ notification: Notification) {
        if let hotkey { UnregisterEventHotKey(hotkey) }
        if let handler { RemoveEventHandler(handler) }
    }
}

@main
struct HotkeyHelper {
    static func main() {
        let app = NSApplication.shared
        app.setActivationPolicy(.accessory)
        let delegate = HotkeyDelegate()
        app.delegate = delegate
        app.run()
    }
}
