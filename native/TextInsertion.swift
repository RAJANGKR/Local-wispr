import AppKit
import ApplicationServices
import Carbon.HIToolbox
import CoreGraphics
import Foundation

// Keep a single-use snapshot of the focused field. Never read its actual text.
final class TextInserter {
    private struct Target {
        let pid: pid_t
        let element: AXUIElement
        let selectionRange: CFTypeRef?
        let directInsertion: Bool
    }

    private var target: Target?

    static func explanation(_ status: String) -> String {
        switch status {
        case "permission", "post_permission": return "Enable Accessibility for VoiceDock."
        case "terminal_app": return "Automatic paste is disabled in terminals."
        case "secure_field": return "Automatic paste is disabled in password fields."
        case "focus_changed": return "The text field or cursor moved."
        case "no_focused_field", "no_active_app": return "Click in the text field before dictating."
        case "expired": return "The target app took too long to respond."
        default: return "No supported editable field was detected."
        }
    }

    func authorize() -> String {
        let options = [kAXTrustedCheckOptionPrompt.takeUnretainedValue() as String: true]
        guard AXIsProcessTrustedWithOptions(options as CFDictionary) else { return "permission" }
        if !CGPreflightPostEventAccess() {
            _ = CGRequestPostEventAccess()
        }
        return CGPreflightPostEventAccess() ? "authorized" : "post_permission"
    }

    private func attribute(_ element: AXUIElement, _ name: String) -> CFTypeRef? {
        var value: CFTypeRef?
        guard AXUIElementCopyAttributeValue(element, name as CFString, &value) == .success else {
            return nil
        }
        return value
    }

    private func isSettable(_ element: AXUIElement, _ name: String) -> Bool {
        var settable: DarwinBoolean = false
        return AXUIElementIsAttributeSettable(element, name as CFString, &settable) == .success
            && settable.boolValue
    }

    private func currentTarget() -> (Target?, String) {
        guard AXIsProcessTrusted() else { return (nil, "permission") }
        guard let app = NSWorkspace.shared.frontmostApplication,
              let bundle = app.bundleIdentifier
        else { return (nil, "no_active_app") }
        // Never send automatic paste keystrokes to known terminal applications.
        guard !["com.apple.Terminal", "com.googlecode.iterm2", "dev.warp.Warp-Stable",
                "io.alacritty", "com.mitchellh.ghostty", "net.kovidgoyal.kitty"].contains(bundle)
        else { return (nil, "terminal_app") }

        let application = AXUIElementCreateApplication(app.processIdentifier)
        AXUIElementSetMessagingTimeout(application, 0.5)
        guard let value = attribute(application, kAXFocusedUIElementAttribute),
              CFGetTypeID(value) == AXUIElementGetTypeID()
        else { return (nil, "no_focused_field") }
        let element = value as! AXUIElement
        AXUIElementSetMessagingTimeout(element, 0.5)

        let role = attribute(element, kAXRoleAttribute) as? String
        let subrole = attribute(element, kAXSubroleAttribute) as? String
        guard subrole != kAXSecureTextFieldSubrole, role != kAXSecureTextFieldSubrole
        else { return (nil, "secure_field") }
        let range = attribute(element, kAXSelectedTextRangeAttribute)
        let webEditor = (role == kAXGroupRole || role == "AXWebArea")
            && attribute(element, "AXEditable") as? Bool == true && range != nil
        guard role == kAXTextFieldRole || role == kAXTextAreaRole || role == kAXComboBoxRole || webEditor
        else { return (nil, "unsupported_role:" + (role ?? "unknown")) }
        if let enabled = attribute(element, kAXEnabledAttribute) as? Bool, !enabled {
            return (nil, "disabled_field")
        }

        // Send a normal paste to browser editors so their own input handlers run.
        let browser = ["com.google.Chrome", "com.apple.Safari", "org.mozilla.firefox",
                       "com.microsoft.edgemac", "com.brave.Browser", "company.thebrowser.Browser",
                       "com.openai.chat"].contains(bundle)
        let direct = isSettable(element, kAXSelectedTextAttribute)
        // Require evidence that this is a text-editing target, not just an
        // arbitrary focused UI element. Some web editors expose only a caret.
        guard direct || isSettable(element, kAXValueAttribute) || range != nil
        else { return (nil, "not_editable") }

        return (Target(pid: app.processIdentifier, element: element,
                       selectionRange: range, directInsertion: direct && !((browser || webEditor) && CGPreflightPostEventAccess())), "captured")
    }

    func capture() -> String {
        target = nil
        let (focused, status) = currentTarget()
        target = focused
        return status
    }

    private func matches(_ original: Target, _ current: Target) -> Bool {
        guard original.pid == current.pid,
              CFEqual(original.element, current.element)
        else { return false }
        if let originalRange = original.selectionRange {
            guard let currentRange = current.selectionRange,
                  CFEqual(originalRange, currentRange)
            else { return false }
        }
        return true
    }

    func insert(_ text: String, deadline: Double) -> String {
        defer { target = nil }
        guard AXIsProcessTrusted() else { return "permission" }
        guard let original = target else { return "no_target" }
        guard let current = currentTarget().0, matches(original, current)
        else { return "focus_changed" }
        guard Date().timeIntervalSince1970 <= deadline else { return "expired" }

        // Method 1: direct insertion, leaving the system clipboard intact.
        if current.directInsertion {
            let result = AXUIElementSetAttributeValue(
                original.element, kAXSelectedTextAttribute as CFString, text as CFString
            )
            if result == .success { return "inserted" }
            // Do not retry if the first operation may already have succeeded.
            guard result == .attributeUnsupported || result == .notImplemented
            else { return "uncertain" }
        }

        // Method 2: a targeted Cmd+V event, only when the original text field
        // remains focused. This replaces clipboard contents and never sends Return.
        guard CGPreflightPostEventAccess() else { return "post_permission" }
        guard let source = CGEventSource(stateID: .combinedSessionState),
              let down = CGEvent(keyboardEventSource: source, virtualKey: CGKeyCode(kVK_ANSI_V), keyDown: true),
              let up = CGEvent(keyboardEventSource: source, virtualKey: CGKeyCode(kVK_ANSI_V), keyDown: false)
        else { return "event_creation_failed" }
        down.flags = .maskCommand
        up.flags = .maskCommand

        let clipboard = NSPasteboard.general
        clipboard.clearContents()
        guard clipboard.setString(text, forType: .string) else { return "clipboard_failed" }
        guard let latest = currentTarget().0, matches(original, latest)
        else { return "focus_changed" }
        guard Date().timeIntervalSince1970 <= deadline else { return "expired" }

        down.postToPid(original.pid)
        up.postToPid(original.pid)
        // CGEvent posting does not confirm the target app actually pasted.
        return "paste_sent"
    }
}
