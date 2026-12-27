import Foundation
import ServiceManagement
import SwiftUI

enum LoginItemState: Equatable {
    case disabled
    case enabled
    case approvalRequired
    case unavailable
    case unknown

    var isRegistered: Bool { self == .enabled || self == .approvalRequired }

    var message: String {
        switch self {
        case .disabled: return "VoiceDock will not launch automatically."
        case .enabled: return "VoiceDock is registered to launch when you log in."
        case .approvalRequired: return "Approval is required in macOS Login Items settings."
        case .unavailable: return "macOS could not find this app's login item."
        case .unknown: return "The login item status could not be determined."
        }
    }
}

// Keep the macOS API behind a small interface so tests need not register an
// actual login item or modify a user's system settings.
protocol LoginItemService {
    var state: LoginItemState { get }
    func register() throws
    func unregister() throws
    func openSettings()
}

struct SystemLoginItemService: LoginItemService {
    var state: LoginItemState {
        switch SMAppService.mainApp.status {
        case .enabled: return .enabled
        case .notRegistered: return .disabled
        case .requiresApproval: return .approvalRequired
        case .notFound: return .unavailable
        @unknown default: return .unknown
        }
    }

    func register() throws { try SMAppService.mainApp.register() }
    func unregister() throws { try SMAppService.mainApp.unregister() }
    func openSettings() { SMAppService.openSystemSettingsLoginItems() }
}

final class LoginItemController: ObservableObject {
    @Published private(set) var state: LoginItemState
    @Published private(set) var errorMessage: String?
    private let service: any LoginItemService

    init(service: any LoginItemService = SystemLoginItemService()) {
        self.service = service
        state = service.state
    }

    func refresh() {
        state = service.state
    }

    func setEnabled(_ enabled: Bool) {
        errorMessage = nil
        refresh()
        // Pending approval is already registered, so don't register twice.
        if (enabled && state.isRegistered) || (!enabled && state == .disabled) { return }
        do {
            if enabled { try service.register() }
            else { try service.unregister() }
        } catch {
            errorMessage = "Couldn't change the login item: \(error.localizedDescription)"
        }
        // The OS, not a stored toggle, is the source of truth.
        refresh()
    }

    func openSystemSettings() {
        service.openSettings()
    }
}
