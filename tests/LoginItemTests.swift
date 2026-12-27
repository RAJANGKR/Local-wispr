import Foundation

private final class FakeService: LoginItemService {
    var state: LoginItemState = .disabled
    var registerCount = 0
    var unregisterCount = 0
    var settingsCount = 0
    var fail = false
    var approvalNeeded = false

    func register() throws {
        registerCount += 1
        if fail { throw NSError(domain: "LoginItemTest", code: 1) }
        state = approvalNeeded ? .approvalRequired : .enabled
    }

    func unregister() throws {
        unregisterCount += 1
        if fail { throw NSError(domain: "LoginItemTest", code: 2) }
        state = .disabled
    }

    func openSettings() { settingsCount += 1 }
}

@main
struct LoginItemTests {
    static func main() {
        let service = FakeService()
        let controller = LoginItemController(service: service)
        precondition(controller.state == .disabled && service.registerCount == 0,
                     "Launching must not register a login item")

        controller.setEnabled(true)
        precondition(controller.state == .enabled && service.registerCount == 1)
        controller.setEnabled(true)
        precondition(service.registerCount == 1, "Do not register twice")
        controller.setEnabled(false)
        precondition(controller.state == .disabled && service.unregisterCount == 1)

        service.approvalNeeded = true
        controller.setEnabled(true)
        precondition(controller.state == .approvalRequired && controller.state.isRegistered)
        controller.openSystemSettings()
        precondition(service.settingsCount == 1)
        service.state = .enabled
        controller.refresh()
        precondition(controller.state == .enabled, "External OS changes must be reflected")

        service.fail = true
        controller.setEnabled(false)
        precondition(controller.state == .enabled && controller.errorMessage != nil,
                     "Failed unregister must not report disabled")
        service.fail = false
        controller.setEnabled(false)
        service.fail = true
        controller.setEnabled(true)
        precondition(controller.state == .disabled && controller.errorMessage != nil,
                     "Failed register must not report enabled")
        print("Login item controller checks passed (mock service; no OS registration).")
    }
}
