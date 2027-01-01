import Foundation

@main
struct DesktopDataTests {
    static func main() throws {
        // New optional history fields must not invalidate earlier saved entries.
        let old = """
        {"id":"11223344-1111-2222-3333-444455556666","date":0,"text":"Hello",
        "engineSeconds":0.5,"refinementSeconds":0.2,"refinementModel":"qwen3:4b"}
        """
        let decoded = try JSONDecoder().decode(DictationEntry.self, from: Data(old.utf8))
        precondition(decoded.text == "Hello")
        precondition(decoded.rawText == nil)
        precondition(decoded.refinementProvider == nil)
        let updated = DictationEntry(id: UUID(), date: Date(), text: "Hello.", engineSeconds: 0.5,
                                     refinementSeconds: 0.2, refinementWarning: nil,
                                     refinementModel: "gemini-helium", refinementAttempts: 1,
                                     rawText: "Um, hello.", language: "en", refinementProvider: "gemini",
                                     fallbackReason: nil)
        let roundTrip = try JSONDecoder().decode(DictationEntry.self, from: JSONEncoder().encode(updated))
        precondition(roundTrip.rawText == "Um, hello.")
        precondition(roundTrip.refinementProvider == "gemini")
        precondition(GeminiCredentials.valid("fake-test-api-key"))
        precondition(!GeminiCredentials.valid("bad key\nheader"))
        precondition(!GeminiCredentials.valid(""))
        precondition(TextInserter.explanation("permission").contains("Accessibility"))
        print("Desktop history migration and key format checks passed (no real Keychain changes).")
    }
}
