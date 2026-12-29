import Foundation
import Security

/// The key is never stored in UserDefaults, the repository, command arguments or logs.
enum GeminiCredentials {
    private static let query: [String: Any] = [
        kSecClass as String: kSecClassGenericPassword,
        kSecAttrService as String: "local.dictation.voicedock.gemini",
        kSecAttrAccount as String: "api-key"
    ]

    static func valid(_ key: String) -> Bool {
        key.range(of: #"^[A-Za-z0-9_.-]{10,512}$"#, options: .regularExpression) != nil
    }

    static func save(_ key: String) -> OSStatus {
        guard valid(key) else { return errSecParam }
        let attributes = [kSecValueData as String: Data(key.utf8)]
        let updated = SecItemUpdate(query as CFDictionary, attributes as CFDictionary)
        if updated != errSecItemNotFound { return updated }
        return SecItemAdd(query.merging(attributes) { _, new in new } as CFDictionary, nil)
    }

    static func load() -> (String?, OSStatus) {
        let request = query.merging([kSecReturnData as String: true,
                                     kSecMatchLimit as String: kSecMatchLimitOne]) { _, new in new }
        var result: CFTypeRef?
        let status = SecItemCopyMatching(request as CFDictionary, &result)
        guard status == errSecSuccess, let data = result as? Data,
              let key = String(data: data, encoding: .utf8), valid(key) else { return (nil, status) }
        return (key, status)
    }

    static func remove() -> OSStatus {
        let status = SecItemDelete(query as CFDictionary)
        return status == errSecItemNotFound ? errSecSuccess : status
    }
}
