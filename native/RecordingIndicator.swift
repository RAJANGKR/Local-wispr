import AppKit
import SwiftUI

/// A passive, temporary status window. It must never take keyboard focus.
private final class PassiveStatusPanel: NSPanel {
    override var canBecomeKey: Bool { false }
    override var canBecomeMain: Bool { false }
}

private enum IndicatorContent {
    case working(phase: DictationPhase, startedAt: Date?, shortcut: Bool, provider: String, preview: String)
    case feedback(DictationFeedback)
}

private struct IndicatorView: View {
    let content: IndicatorContent
    private let accent = Color(red: 0.63, green: 0.93, blue: 0.80)
    private let warm = Color(red: 1, green: 0.72, blue: 0.45)

    var body: some View {
        HStack(spacing: 12) {
            switch content {
            case let .working(phase, startedAt, shortcut, provider, preview):
                if phase == .recording {
                    Image(systemName: startedAt == nil ? "mic" : "mic.fill")
                        .foregroundStyle(startedAt == nil ? accent : warm)
                        .font(.system(size: 20, weight: .medium))
                        .frame(width: 36, height: 36)
                        .background(.white.opacity(0.10), in: RoundedRectangle(cornerRadius: 11))
                    VStack(alignment: .leading, spacing: 4) {
                        HStack(spacing: 8) {
                            Text(startedAt == nil ? "Opening microphone" : "Recording")
                                .font(.system(size: 13, weight: .semibold))
                            if let startedAt {
                                TimelineView(.periodic(from: startedAt, by: 1)) { context in
                                    let seconds = max(0, Int(context.date.timeIntervalSince(startedAt)))
                                    Text(String(format: "%d:%02d", seconds / 60, seconds % 60))
                                        .monospacedDigit()
                                        .foregroundStyle(warm)
                                        .font(.system(size: 12, weight: .medium))
                                }
                            }
                        }
                        Text(preview.isEmpty ? (shortcut ? "⌃ ⇧ Space to finish" : "Stop from VoiceDock") : preview)
                            .lineLimit(2).truncationMode(.head)
                            .font(.system(size: 11)).foregroundStyle(.white.opacity(0.64))
                    }
                } else {
                    ProgressView().controlSize(.small).tint(accent)
                        .frame(width: 36, height: 36)
                    VStack(alignment: .leading, spacing: 4) {
                        Text(phase == .refining ? "Refining text" : phase == .transcribing ? "Transcribing" : "Finishing recording")
                            .font(.system(size: 13, weight: .semibold))
                        Text(phase == .refining ? (provider == "gemini" ? "Gemini is editing online" : "Qwen is editing locally") : phase == .transcribing ? "TinyASR is finalizing locally" : "Closing microphone")
                            .font(.system(size: 11)).foregroundStyle(.white.opacity(0.64))
                    }
                }
            case let .feedback(feedback):
                Image(systemName: feedback.warning ? "exclamationmark.triangle.fill" : "checkmark.circle.fill")
                    .font(.system(size: 21, weight: .medium))
                    .foregroundStyle(feedback.warning ? warm : accent)
                    .frame(width: 36, height: 36)
                    .background(.white.opacity(0.10), in: RoundedRectangle(cornerRadius: 11))
                VStack(alignment: .leading, spacing: 4) {
                    Text(feedback.title).font(.system(size: 13, weight: .semibold))
                    Text(feedback.detail).font(.system(size: 11)).foregroundStyle(.white.opacity(0.64))
                        .lineLimit(2)
                }
            }
            Spacer(minLength: 0)
        }
        .padding(13)
        .foregroundStyle(.white)
        .frame(width: 296, height: 70, alignment: .leading)
        .background(Color(red: 0.09, green: 0.19, blue: 0.20), in: RoundedRectangle(cornerRadius: 17))
        .overlay(RoundedRectangle(cornerRadius: 17).strokeBorder(.white.opacity(0.11), lineWidth: 1))
        .accessibilityElement(children: .combine)
    }
}

final class RecordingIndicatorController {
    private var panel: PassiveStatusPanel?
    private var wasBusy = false
    private var dismiss: DispatchWorkItem?

    /// Runs on the main thread when the existing backend state machine changes.
    func update(_ backend: DesktopBackend) {
        dismiss?.cancel()
        dismiss = nil
        guard backend.showIndicator else {
            hide()
            wasBusy = false
            return
        }

        if backend.phase.busy {
            present(.working(phase: backend.phase, startedAt: backend.recordingStartedAt,
                             shortcut: backend.shortcutAvailable, provider: backend.activeRefinementProvider, preview: backend.preview))
            wasBusy = true
        } else if wasBusy, let feedback = backend.feedback {
            wasBusy = false
            present(.feedback(feedback))
            let task = DispatchWorkItem { [weak self] in self?.hide() }
            dismiss = task
            DispatchQueue.main.asyncAfter(deadline: .now() + (feedback.warning ? 3.3 : 1.9), execute: task)
        } else {
            wasBusy = false
            hide()
        }
    }

    private func present(_ content: IndicatorContent) {
        let statusWindow: PassiveStatusPanel
        if let panel {
            statusWindow = panel
        } else {
            statusWindow = PassiveStatusPanel(contentRect: NSRect(x: 0, y: 0, width: 296, height: 70),
                                              styleMask: [.borderless, .nonactivatingPanel],
                                              backing: .buffered, defer: false)
            statusWindow.title = "VoiceDock status"
            statusWindow.isReleasedWhenClosed = false
            statusWindow.isFloatingPanel = true
            statusWindow.level = .floating
            statusWindow.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary, .ignoresCycle]
            statusWindow.hidesOnDeactivate = false
            statusWindow.ignoresMouseEvents = true
            statusWindow.isOpaque = false
            statusWindow.backgroundColor = .clear
            statusWindow.hasShadow = true
            panel = statusWindow
        }
        let wasVisible = statusWindow.isVisible
        statusWindow.contentViewController = NSHostingController(rootView: IndicatorView(content: content))
        if !wasVisible {
            // Choose the display where the user is working, and keep clear of its Dock.
            let mouse = NSEvent.mouseLocation
            let screen = NSScreen.screens.first { $0.frame.contains(mouse) } ?? NSScreen.main
            if let bounds = screen?.visibleFrame {
                statusWindow.setFrameOrigin(NSPoint(x: bounds.midX - 148, y: bounds.minY + 24))
            }
            // Never call makeKeyAndOrderFront or activate the application here.
            statusWindow.orderFrontRegardless()
        }
    }

    func hide() {
        panel?.orderOut(nil)
    }

    func shutdown() {
        dismiss?.cancel()
        hide()
        panel = nil
    }
}
