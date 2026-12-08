import AppKit
import SwiftUI

final class AppDelegate: NSObject, NSApplicationDelegate {
    func applicationWillTerminate(_ notification: Notification) {
        Task {
            await BackendProcessManager.shared.stop()
        }
    }
}

struct X2NotionApp: App {
    @NSApplicationDelegateAdaptor(AppDelegate.self) var appDelegate

    var body: some Scene {
        WindowGroup("x2notion") {
            ContentView()
        }
    }
}

@main
enum X2NotionEntryPoint {
    @MainActor
    static func main() async {
        let arguments = Array(CommandLine.arguments.dropFirst())
        guard arguments.first == "import" else {
            X2NotionApp.main()
            return
        }
        do {
            try await ImportCommand.run(Array(arguments.dropFirst()))
            await BackendProcessManager.shared.stop()
        } catch {
            await BackendProcessManager.shared.stop()
            FileHandle.standardError.write(Data("x2notion: \(error.localizedDescription)\n".utf8))
            exit(EXIT_FAILURE)
        }
    }
}
