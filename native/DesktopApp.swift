import AppKit
import SwiftUI

private let ink = Color(red: 0.10, green: 0.20, blue: 0.19)
private let slate = Color(red: 0.13, green: 0.23, blue: 0.23)
private let mint = Color(red: 0.56, green: 0.92, blue: 0.77)
private let canvas = Color(red: 0.96, green: 0.97, blue: 0.95)
private let muted = Color(red: 0.37, green: 0.44, blue: 0.42)
private let cardBorder = Color(red: 0.88, green: 0.91, blue: 0.88)

private enum Page: String, CaseIterable {
    case home = "Overview"
    case history = "History"
    case settings = "Settings"
    var icon: String {
        switch self {
        case .home: return "square.grid.2x2"
        case .history: return "clock.arrow.circlepath"
        case .settings: return "slider.horizontal.3"
        }
    }
}

struct DesktopView: View {
    @ObservedObject var backend: DesktopBackend
    @ObservedObject var loginItems: LoginItemController
    @State private var page: Page = .home
    @State private var search = ""
    @State private var confirmClear = false
    @State private var copiedID: UUID?
    @State private var keyDraft = ""
    @State private var confirmRemoveKey = false
    var body: some View {
        HStack(spacing: 0) {
            sidebar
            ScrollView {
                VStack(alignment: .leading, spacing: 24) {
                    header
                    switch page {
                    case .home: home
                    case .history: history
                    case .settings: settings
                    }
                }
                .frame(maxWidth: 1000, alignment: .leading)
                .padding(32)
                .frame(maxWidth: .infinity, alignment: .leading)
            }
            .background(canvas)
        }
        .frame(minWidth: 820, minHeight: 570)
        .preferredColorScheme(.light)
        .confirmationDialog("Delete all saved dictations?", isPresented: $confirmClear, titleVisibility: .visible) {
            Button("Delete all", role: .destructive) { backend.clearHistory() }
            Button("Cancel", role: .cancel) {}
        } message: { Text("This removes history from this Mac. It does not clear the system clipboard.") }
        .confirmationDialog("Remove the saved Gemini API key?", isPresented: $confirmRemoveKey, titleVisibility: .visible) {
            Button("Remove key", role: .destructive) { backend.removeGeminiKey(); keyDraft = "" }
            Button("Cancel", role: .cancel) {}
        } message: { Text("VoiceDock will switch to local Qwen refinement.") }
    }

    private var sidebar: some View {
        VStack(alignment: .leading, spacing: 25) {
            HStack(spacing: 10) {
                ZStack {
                    RoundedRectangle(cornerRadius: 10).fill(mint).frame(width: 38, height: 38)
                    Image(systemName: "waveform").font(.system(size: 21, weight: .semibold)).foregroundStyle(ink)
                }
                VStack(alignment: .leading, spacing: 2) {
                    Text("VoiceDock").font(.system(size: 18, weight: .semibold))
                    Text("Voice workspace").font(.system(size: 11)).foregroundStyle(.white.opacity(0.58))
                }
            }
            VStack(alignment: .leading, spacing: 7) {
                ForEach(Page.allCases, id: \.self) { item in
                    Button {
                        page = item
                    } label: {
                        HStack(spacing: 11) {
                            Image(systemName: item.icon).font(.system(size: 15, weight: .medium)).frame(width: 20)
                            Text(item.rawValue).font(.system(size: 14, weight: .medium))
                            Spacer()
                            if page == item {
                                Circle().fill(mint).frame(width: 5, height: 5)
                            }
                        }
                        .padding(.horizontal, 12).padding(.vertical, 12)
                        .background(page == item ? Color.white.opacity(0.13) : Color.clear, in: RoundedRectangle(cornerRadius: 9))
                        .foregroundStyle(page == item ? .white : .white.opacity(0.70))
                        .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .accessibilityAddTraits(page == item ? .isSelected : [])
                }
            }
            Spacer()
            VStack(alignment: .leading, spacing: 9) {
                HStack(spacing: 7) {
                    Circle().fill(backend.phase == .unavailable ? .orange : mint).frame(width: 7, height: 7)
                    Text(backend.phase == .unavailable ? "Engine unavailable" : "On-device engine").font(.system(size: 12, weight: .medium))
                }
                Text(backend.cloudEnabled ? "TinyASR + Gemini" : backend.refine ? "TinyASR + Ollama" : "TinyASR only").font(.system(size: 11)).foregroundStyle(.white.opacity(0.52))
            }
            .padding(12)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(.white.opacity(0.075), in: RoundedRectangle(cornerRadius: 10))
            Button { NSApplication.shared.terminate(nil) } label: {
                Label("Quit VoiceDock", systemImage: "power").font(.system(size: 12)).foregroundStyle(.white.opacity(0.66))
            }.buttonStyle(.plain)
        }
        .padding(18)
        .frame(width: 212)
        .frame(maxHeight: .infinity)
        .foregroundStyle(.white)
        .background(slate)
    }

    private var header: some View {
        HStack(alignment: .firstTextBaseline) {
            VStack(alignment: .leading, spacing: 6) {
                Text(page == .home ? "Your voice workspace" : page.rawValue)
                    .font(.system(size: 30, weight: .semibold)).foregroundStyle(ink)
                Text(page == .home ? "Dictate anywhere on your Mac." : page == .history ? "Find and reuse your saved dictations." : "Make dictation work the way you want.")
                    .font(.system(size: 13)).foregroundStyle(muted)
            }
            Spacer()
            HStack(spacing: 6) {
                Image(systemName: backend.cloudEnabled ? "cloud" : "lock.shield")
                Text(backend.cloudEnabled ? "Cloud text refinement" : "Local processing")
            }.font(.system(size: 11, weight: .medium)).foregroundStyle(ink)
                .padding(.vertical, 7).padding(.horizontal, 10)
                .background(Color.white, in: Capsule())
                .overlay(Capsule().strokeBorder(cardBorder))
        }
    }

    private var home: some View {
        VStack(alignment: .leading, spacing: 22) {
            HStack(alignment: .center, spacing: 20) {
                VStack(alignment: .leading, spacing: 13) {
                    HStack(spacing: 7) {
                        Circle().fill(backend.phase == .recording ? Color.orange : mint).frame(width: 8, height: 8)
                        Text(backend.phase.rawValue).font(.system(size: 14, weight: .medium)).foregroundStyle(.white)
                    }
                    Text(backend.phase == .recording ? "Go ahead, speak." : "Speak. We'll type.")
                        .font(.system(size: 30, weight: .semibold)).foregroundStyle(.white)
                    Text(backend.preview.isEmpty ? backend.status : backend.preview).font(.system(size: 13)).foregroundStyle(.white.opacity(0.75))
                        .fixedSize(horizontal: false, vertical: true)
                    HStack(spacing: 9) {
                        if backend.phase == .unavailable {
                            actionButton("Restart engine", icon: "arrow.clockwise") { backend.startEngine() }
                        } else {
                            actionButton(backend.phase == .recording ? "Stop recording" : "Start recording",
                                         icon: backend.phase == .recording ? "stop.fill" : "mic.fill") { backend.toggle() }
                                .disabled(backend.testingGemini || (backend.phase != .ready && backend.phase != .recording))
                        }
                        if backend.phase.busy {
                            Button("Cancel") { backend.cancelSession() }.foregroundStyle(.white).buttonStyle(.plain)
                        }
                        if backend.shortcutAvailable && !backend.phase.busy {
                            Text("⌃ ⇧ Space").font(.system(size: 12, weight: .medium, design: .monospaced))
                                .padding(.horizontal, 10).padding(.vertical, 9)
                                .background(.white.opacity(0.12), in: RoundedRectangle(cornerRadius: 7))
                                .foregroundStyle(.white)
                        }
                    }
                    if !backend.shortcutAvailable {
                        Text("Global shortcut unavailable. Close other dictation sessions.")
                            .font(.system(size: 11)).foregroundStyle(.white.opacity(0.75))
                    }
                }
                Spacer(minLength: 4)
                ZStack {
                    Circle().stroke(mint.opacity(0.12), lineWidth: 1).frame(width: 148, height: 148)
                    Circle().stroke(mint.opacity(0.25), lineWidth: 1).frame(width: 120, height: 120)
                    Circle().fill(mint.opacity(0.13)).frame(width: 92, height: 92)
                    Image(systemName: backend.phase == .recording ? "waveform" : backend.phase.busy ? "ellipsis" : "mic.fill")
                        .font(.system(size: 38, weight: .medium)).foregroundStyle(mint)
                }.accessibilityHidden(true)
            }
            .padding(24)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(ink, in: RoundedRectangle(cornerRadius: 17))
            if let latest = backend.latest, !backend.saveHistory {
                VStack(alignment: .leading, spacing: 10) {
                    Text("Latest dictation").font(.system(size: 17, weight: .semibold)).foregroundStyle(ink)
                    entryRow(latest, allowDelete: false)
                        .padding(14).background(.white, in: RoundedRectangle(cornerRadius: 12))
                }
            }
            HStack(spacing: 12) {
                metric("Saved dictations", value: "\(backend.entries.count)", icon: "text.bubble")
                metric("Words saved", value: "\(backend.entries.reduce(0) { $0 + $1.wordCount })", icon: "text.alignleft")
                metric("Avg. processing", value: backend.entries.isEmpty ? "—" : String(format: "%.1fs", backend.entries.reduce(0) { $0 + $1.totalSeconds } / Double(backend.entries.count)), icon: "timer")
            }
            HStack {
                Text("Recent dictations").font(.system(size: 19, weight: .semibold)).foregroundStyle(ink)
                Spacer()
                Button { page = .history } label: {
                    Label("View history", systemImage: "arrow.right").labelStyle(.titleAndIcon).font(.system(size: 12, weight: .medium))
                }.buttonStyle(.plain).foregroundStyle(ink)
            }
            entryList(Array(backend.entries.prefix(5)))
        }
    }

    private func actionButton(_ text: String, icon: String, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            Label(text, systemImage: icon)
                .font(.system(size: 13, weight: .semibold))
                .padding(.horizontal, 14).padding(.vertical, 10)
                .background(mint, in: RoundedRectangle(cornerRadius: 8))
                .foregroundStyle(ink)
        }.buttonStyle(.plain)
    }

    private func metric(_ label: String, value: String, icon: String) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack {
                Text(label).font(.system(size: 11, weight: .medium)).foregroundStyle(muted)
                Spacer(minLength: 3)
                Image(systemName: icon).font(.system(size: 13)).foregroundStyle(muted)
            }
            Text(value).font(.system(size: 25, weight: .semibold, design: .rounded)).foregroundStyle(ink)
                .monospacedDigit()
        }
        .padding(16)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(.white, in: RoundedRectangle(cornerRadius: 12))
        .overlay(RoundedRectangle(cornerRadius: 12).strokeBorder(cardBorder))
    }

    private var history: some View {
        VStack(alignment: .leading, spacing: 16) {
            HStack {
                HStack(spacing: 8) {
                    Image(systemName: "magnifyingglass").foregroundStyle(muted)
                    TextField("Search dictations", text: $search).textFieldStyle(.plain)
                    if !search.isEmpty {
                        Button { search = "" } label: { Image(systemName: "xmark.circle.fill") }.buttonStyle(.plain)
                    }
                }
                .padding(12).background(.white, in: RoundedRectangle(cornerRadius: 10))
                .overlay(RoundedRectangle(cornerRadius: 10).strokeBorder(cardBorder))
                Button { backend.exportHistory() } label: {
                    Label("Export", systemImage: "square.and.arrow.up")
                }.disabled(backend.entries.isEmpty)
                Button("Clear history", role: .destructive) { confirmClear = true }
                    .disabled(backend.entries.isEmpty)
            }
            entryList(backend.entries.filter { search.isEmpty || $0.text.localizedCaseInsensitiveContains(search) })
        }
    }

    private func entryList(_ entries: [DictationEntry]) -> some View {
        VStack(spacing: 0) {
            if entries.isEmpty {
                VStack(spacing: 10) {
                    Image(systemName: "text.bubble").font(.system(size: 24)).foregroundStyle(muted)
                    Text(search.isEmpty ? "No saved dictations yet" : "No matching dictations")
                        .font(.system(size: 14, weight: .semibold)).foregroundStyle(ink)
                    Text(search.isEmpty ? (backend.saveHistory ? "Your recorded text will appear here." : "History saving is turned off in Settings.") : "Try a different search.")
                        .font(.system(size: 12)).foregroundStyle(muted)
                }.frame(maxWidth: .infinity).padding(28)
            } else {
                ForEach(entries) { entry in
                    entryRow(entry, allowDelete: true).padding(16)
                    if entry.id != entries.last?.id { Divider().padding(.horizontal, 16) }
                }
            }
        }
        .background(.white, in: RoundedRectangle(cornerRadius: 12))
        .overlay(RoundedRectangle(cornerRadius: 12).strokeBorder(cardBorder))
    }

    private func entryRow(_ entry: DictationEntry, allowDelete: Bool) -> some View {
        HStack(alignment: .top, spacing: 14) {
            VStack(alignment: .leading, spacing: 5) {
                Text(entry.date.formatted(date: .abbreviated, time: .shortened))
                    .font(.system(size: 11, weight: .medium)).foregroundStyle(muted)
                Text(entry.text).font(.system(size: 14)).foregroundStyle(ink).textSelection(.enabled)
                    .fixedSize(horizontal: false, vertical: true)
                Text("\(entry.wordCount) words  ·  \(String(format: "%.1f", entry.totalSeconds))s processing")
                    .font(.system(size: 11)).foregroundStyle(muted)
                if let refinementSeconds = entry.refinementSeconds {
                    let modelLabel = entry.refinementProvider == "gemini" ? (entry.refinementModel ?? "Gemini") :
                        entry.refinementModel == "qwen3:1.7b" ? "Qwen 1.7B" :
                        entry.refinementWarning == nil ? "Qwen 4B" : "Refinement attempt"
                    Text(String(format: "Speech %.2fs · %@ %.2fs", entry.engineSeconds, modelLabel, refinementSeconds)
                         + (entry.fallbackReason != nil ? " (includes cloud attempt)" :
                            entry.refinementAttempts == 2 ? " · 2 attempts" : ""))
                        .font(.system(size: 11)).foregroundStyle(muted)
                }
                if let language = entry.language {
                    Text("Language: \(Locale.current.localizedString(forLanguageCode: language) ?? language)")
                        .font(.system(size: 11)).foregroundStyle(muted)
                }
                if let reason = entry.fallbackReason {
                    Label(entry.refinementProvider == "local" ? "Gemini unavailable · local Qwen used" : "Gemini unavailable", systemImage: "arrow.triangle.branch")
                        .font(.system(size: 11)).foregroundStyle(.orange).help(reason)
                }
                if let raw = entry.rawText, raw != entry.text {
                    DisclosureGroup("Original transcript") {
                        VStack(alignment: .leading, spacing: 8) {
                            Text(raw).font(.system(size: 13)).textSelection(.enabled)
                            Button("Copy original") { backend.copy(raw) }
                        }.frame(maxWidth: .infinity, alignment: .leading).padding(.top, 6)
                    }.font(.system(size: 12)).foregroundStyle(muted)
                }
                if let warning = entry.refinementWarning {
                    Label("TinyASR only · refinement skipped", systemImage: "exclamationmark.circle")
                        .font(.system(size: 11)).foregroundStyle(.orange)
                        .help(warning)
                }
            }
            Spacer(minLength: 0)
            Button {
                if backend.copy(entry.text) {
                    copiedID = entry.id
                    DispatchQueue.main.asyncAfter(deadline: .now() + 1.5) {
                        if copiedID == entry.id { copiedID = nil }
                    }
                }
            } label: {
                Image(systemName: copiedID == entry.id ? "checkmark" : "doc.on.doc")
                    .frame(width: 28, height: 28)
            }.buttonStyle(.plain).foregroundStyle(ink).help("Copy transcript").accessibilityLabel("Copy transcript")
            if allowDelete {
                Button { backend.remove(entry.id) } label: {
                    Image(systemName: "trash").frame(width: 28, height: 28)
                }.buttonStyle(.plain).foregroundStyle(muted).help("Delete transcript").accessibilityLabel("Delete transcript")
            }
        }
    }

    private var settings: some View {
        VStack(alignment: .leading, spacing: 20) {
            settingsCard("Startup", icon: "power") {
                VStack(alignment: .leading, spacing: 10) {
                    Toggle("Launch VoiceDock at login", isOn: Binding(
                        get: { loginItems.state.isRegistered },
                        set: { loginItems.setEnabled($0) }
                    )).toggleStyle(.switch)
                    Text(loginItems.state.message).font(.system(size: 12)).foregroundStyle(muted)
                    if let error = loginItems.errorMessage {
                        Text(error).font(.system(size: 12)).foregroundStyle(.orange)
                    }
                    Button("Open Login Items settings") { loginItems.openSystemSettings() }
                    Divider()
                    Toggle("Show dashboard when app launches", isOn: $backend.openDashboardOnLaunch).toggleStyle(.switch)
                    Text("Turn this off to start quietly in the menu bar. VoiceDock only opens the microphone when you initiate dictation.")
                        .font(.system(size: 12)).foregroundStyle(muted)
                    Text(backend.packaged ? "Packaged build: Python and its libraries are bundled. TinyASR is bundled. Ollama models stay in your local cache." : "Development build: keep VoiceDock and its Python environment in the project directory.")
                        .font(.system(size: 11)).foregroundStyle(muted)
                }
            }
            settingsCard("Speech recognition", icon: "waveform") {
                VStack(alignment: .leading, spacing: 8) {
                    Label("TinyASR · live preview and final pass", systemImage: "waveform")
                    Picker("Spoken language", selection: $backend.language) {
                        Text("Auto-detect").tag("auto")
                        Text("English").tag("en")
                        Text("Hindi").tag("hi")
                        Text("Marathi").tag("mr")
                    }.disabled(backend.phase.busy)
                    Text("One language per recording. Choose a language for faster previews, or let TinyASR detect it from the first few seconds.")
                        .font(.system(size: 12)).foregroundStyle(muted)
                    Text("English, Hindi and Marathi packs work offline.")
                        .font(.system(size: 12)).foregroundStyle(muted)
                }
            }
            settingsCard("Custom vocabulary", icon: "character.book.closed") {
                VStack(alignment: .leading, spacing: 8) {
                    Text("Names and technical terms")
                        .font(.system(size: 12, weight: .medium))
                    TextField("e.g. TinyASR, Qwen, Ollama", text: $backend.vocabulary, axis: .vertical)
                        .textFieldStyle(.roundedBorder)
                        .lineLimit(2...4)
                        .disabled(backend.phase.busy)
                    Text("Separate terms with commas or new lines. TinyASR restores capitalization for matching terms after recognition.")
                        .font(.system(size: 12)).foregroundStyle(muted)
                    Text("Optional · up to 30 terms and 600 UTF-8 bytes")
                        .font(.system(size: 11)).foregroundStyle(backend.vocabulary.utf8.count > 600 ? Color.orange : muted)
                }
            }
            settingsCard("Text refinement", icon: "wand.and.stars") {
                VStack(alignment: .leading, spacing: 11) {
                    Toggle("Refine transcripts", isOn: $backend.refine).toggleStyle(.switch)
                    Picker("Engine", selection: $backend.provider) {
                        Text("Local Qwen (offline)").tag("local")
                        Text("Gemini (online, with local fallback)").tag("gemini")
                    }.disabled(!backend.refine)
                    if backend.provider == "gemini" {
                        Label("Only the current transcript is sent to Google's API. Audio and saved history stay on this Mac. Free-tier requests may be used to improve Google's products. Use local mode for sensitive dictation.", systemImage: "cloud")
                            .font(.system(size: 12)).foregroundStyle(.orange)
                        TextField("Gemini model ID", text: $backend.geminiModel)
                            .textFieldStyle(.roundedBorder)
                            .help("Use a currently available model ID from Google AI Studio.")
                        HStack {
                            SecureField("Paste your Gemini API key", text: $keyDraft)
                                .textFieldStyle(.roundedBorder)
                            Button("Save key") {
                                if backend.saveGeminiKey(keyDraft) { keyDraft = "" }
                            }.disabled(keyDraft.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                        }
                        HStack(spacing: 10) {
                            Button("Get API key") {
                                if let url = URL(string: "https://aistudio.google.com/api-keys") {
                                    NSWorkspace.shared.open(url)
                                }
                            }
                            Button("Test Gemini") { backend.testGemini() }
                                .disabled(!backend.hasGeminiKey || backend.phase != .ready || backend.testingGemini)
                            Button("Remove key", role: .destructive) { confirmRemoveKey = true }
                                .disabled(!backend.hasGeminiKey)
                            if backend.testingGemini { ProgressView().controlSize(.small) }
                        }
                        Text(backend.geminiStatus)
                            .font(.system(size: 12))
                            .foregroundStyle(backend.geminiTestSucceeded == false ? Color.orange : muted)
                            .textSelection(.enabled)
                        Divider()
                    }
                    Picker(backend.provider == "gemini" ? "Local fallback model" : "Local model", selection: $backend.refinementModel) {
                        Text("Qwen3 4B · balanced").tag("qwen3:4b")
                        Text("Qwen3 1.7B · lightweight").tag("qwen3:1.7b")
                    }.disabled(!backend.refine)
                    if backend.refinementModel == "qwen3:1.7b" {
                        Text("If not installed, run ollama pull qwen3:1.7b once in Terminal.")
                            .font(.system(size: 12)).foregroundStyle(muted)
                    }
                    Picker("Writing style", selection: $backend.writingStyle) {
                        Text("Natural · clean up speech").tag("clean")
                        Text("Professional · polished wording").tag("professional")
                        Text("Structured · paragraphs and lists").tag("structured")
                    }.disabled(!backend.refine)
                    Text("Local Qwen requires Ollama and a downloaded model. If the selected editor fails, VoiceDock keeps the original transcript.")
                        .font(.system(size: 12)).foregroundStyle(muted)
                }
                .disabled(backend.phase.busy || backend.testingGemini)
                .onAppear { if backend.provider == "gemini" { backend.refreshGeminiKey() } }
                .onChange(of: backend.provider) { _, selection in
                    keyDraft = ""
                    if selection == "gemini" { backend.refreshGeminiKey() }
                }
            }
            settingsCard("Shortcut & insertion", icon: "keyboard") {
                VStack(alignment: .leading, spacing: 12) {
                    HStack { Text("Start / stop dictation"); Spacer(); Text("⌃ ⇧ Space").font(.system(.body, design: .monospaced)) }
                    Divider()
                    Toggle("Show floating recording indicator", isOn: $backend.showIndicator).toggleStyle(.switch)
                    Toggle("Insert into the original focused field", isOn: $backend.autoPaste).toggleStyle(.switch).disabled(backend.phase.busy)
                    Text("When insertion isn't safe or available, the transcript is copied to the clipboard.")
                        .font(.system(size: 12)).foregroundStyle(muted)
                    Button("Check Accessibility permission") { backend.authorize() }
                    if !backend.insertionStatus.isEmpty {
                        Text(backend.insertionStatus).font(.system(size: 12)).foregroundStyle(muted)
                    }
                    if !backend.shortcutAvailable {
                        Text("Shortcut registration failed. Quit the terminal hotkey session and reopen VoiceDock.").font(.system(size: 12)).foregroundStyle(.orange)
                    }
                }
            }
            settingsCard("Privacy & history", icon: "lock.shield") {
                VStack(alignment: .leading, spacing: 10) {
                    Toggle("Save dictation history on this Mac", isOn: $backend.saveHistory).toggleStyle(.switch)
                    Text("Only the latest 250 saved transcripts are retained locally, including the original text for new dictations. Audio is temporary. Turning history off does not delete previous entries.")
                        .font(.system(size: 12)).foregroundStyle(muted)
                    Button("Clear saved history", role: .destructive) { confirmClear = true }.disabled(backend.entries.isEmpty)
                }
            }
        }
        .onAppear { loginItems.refresh() }
    }

    private func settingsCard<Content: View>(_ title: String, icon: String, @ViewBuilder content: () -> Content) -> some View {
        VStack(alignment: .leading, spacing: 15) {
            Label(title, systemImage: icon).font(.system(size: 16, weight: .semibold)).foregroundStyle(ink)
            content().foregroundStyle(ink)
        }
        .padding(18).frame(maxWidth: .infinity, alignment: .leading)
        .background(.white, in: RoundedRectangle(cornerRadius: 12))
        .overlay(RoundedRectangle(cornerRadius: 12).strokeBorder(cardBorder))
    }
}

final class DesktopDelegate: NSObject, NSApplicationDelegate, NSWindowDelegate {
    private let backend = DesktopBackend()
    private let indicator = RecordingIndicatorController()
    private let loginItems = LoginItemController()
    private var window: NSWindow?
    private var item: NSStatusItem?

    // This app creates NSApplication directly, so there is no storyboard
    // installing the Edit menu. Nil targets route actions to the focused editor.
    private func installMainMenu() {
        let bar = NSMenu()
        let application = NSMenu(title: "VoiceDock")
        bar.addItem(withTitle: "VoiceDock", action: nil, keyEquivalent: "").submenu = application
        application.addItem(withTitle: "Hide VoiceDock", action: #selector(NSApplication.hide(_:)), keyEquivalent: "h")
        application.addItem(.separator())
        application.addItem(withTitle: "Quit VoiceDock", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        let edit = NSMenu(title: "Edit")
        bar.addItem(withTitle: "Edit", action: nil, keyEquivalent: "").submenu = edit
        edit.addItem(withTitle: "Undo", action: Selector(("undo:")), keyEquivalent: "z")
        edit.addItem(withTitle: "Redo", action: Selector(("redo:")), keyEquivalent: "z")
            .keyEquivalentModifierMask = [.command, .shift]
        edit.addItem(.separator())
        edit.addItem(withTitle: "Cut", action: #selector(NSText.cut(_:)), keyEquivalent: "x")
        edit.addItem(withTitle: "Copy", action: #selector(NSText.copy(_:)), keyEquivalent: "c")
        edit.addItem(withTitle: "Paste", action: #selector(NSText.paste(_:)), keyEquivalent: "v")
        edit.addItem(withTitle: "Select All", action: #selector(NSText.selectAll(_:)), keyEquivalent: "a")
        NSApp.mainMenu = bar
    }

    func applicationDidFinishLaunching(_ notification: Notification) {
        installMainMenu()
        let appWindow = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 1080, height: 730),
                                 styleMask: [.titled, .closable, .miniaturizable, .resizable],
                                 backing: .buffered, defer: false)
        appWindow.title = "VoiceDock"
        appWindow.minSize = NSSize(width: 840, height: 600)
        appWindow.isReleasedWhenClosed = false
        appWindow.contentViewController = NSHostingController(rootView: DesktopView(backend: backend, loginItems: loginItems))
        appWindow.center()
        appWindow.delegate = self
        window = appWindow
        item = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
        backend.onStateChange = { [weak self] in
            guard let self else { return }
            self.updateMenu()
            self.indicator.update(self.backend)
        }
        backend.registerShortcut()
        updateMenu()
        backend.startEngine()
        if backend.openDashboardOnLaunch { showWindow() }
    }

    private func updateMenu() {
        guard let item else { return }
        let active = backend.phase == .recording
        item.button?.image = NSImage(systemSymbolName: active ? "mic.fill" : "waveform", accessibilityDescription: "VoiceDock")
        item.button?.toolTip = backend.phase.rawValue
        item.button?.contentTintColor = active ? .systemOrange : nil
        let menu = NSMenu()
        let label = NSMenuItem(title: backend.phase.rawValue, action: nil, keyEquivalent: "")
        label.isEnabled = false
        menu.addItem(label)
        let toggle = NSMenuItem(title: active ? "Stop dictation" : "Start dictation", action: #selector(toggleRecording), keyEquivalent: "")
        toggle.target = self
        toggle.isEnabled = !backend.testingGemini && (backend.phase == .ready || active)
        menu.autoenablesItems = false
        menu.addItem(toggle)
        if backend.phase.busy {
            let cancel = NSMenuItem(title: "Cancel dictation", action: #selector(cancelRecording), keyEquivalent: "")
            cancel.target = self
            menu.addItem(cancel)
        }
        let show = NSMenuItem(title: "Open VoiceDock", action: #selector(showWindow), keyEquivalent: "")
        show.target = self
        menu.addItem(show)
        menu.addItem(.separator())
        let quit = NSMenuItem(title: "Quit VoiceDock", action: #selector(quitApp), keyEquivalent: "q")
        quit.target = self
        menu.addItem(quit)
        item.menu = menu
    }

    @objc private func cancelRecording() { backend.cancelSession() }
    @objc private func toggleRecording() { backend.toggle() }
    @objc private func showWindow() {
        NSApplication.shared.activate(ignoringOtherApps: true)
        window?.makeKeyAndOrderFront(nil)
    }
    @objc private func quitApp() { NSApplication.shared.terminate(nil) }
    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { false }
    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool { showWindow(); return true }
    func applicationDidBecomeActive(_ notification: Notification) { loginItems.refresh() }
    func applicationWillTerminate(_ notification: Notification) {
        indicator.shutdown()
        backend.shutdown()
    }
}

@main
struct VoiceDock {
    static func main() {
        let app = NSApplication.shared
        app.setActivationPolicy(.regular)
        let delegate = DesktopDelegate()
        app.delegate = delegate
        app.run()
    }
}
