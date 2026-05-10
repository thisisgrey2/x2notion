import Foundation

actor BackendProcessManager {
    static let shared = BackendProcessManager()

    private var process: Process?
    private var baseURL: URL?
    private var stderrPipe: Pipe?

    func ensureStarted() async throws -> URL {
        if let url = baseURL {
            return url
        }

        let process = Process()
        let stdout = Pipe()
        let stderr = Pipe()

        process.standardOutput = stdout
        process.standardError = stderr
        process.executableURL = try resolvePythonExecutable()
        process.arguments = [try resolveBackendScriptPath(), "--host", "127.0.0.1", "--port", "0"]

        try process.run()

        self.process = process
        self.stderrPipe = stderr

        let startupData = try await readStartupLine(from: stdout.fileHandleForReading)
        let startupURL = try parseStartupURL(from: startupData)

        self.baseURL = startupURL
        return startupURL
    }

    func stop() {
        process?.terminate()
        process = nil
        baseURL = nil
    }

    func restart() async throws -> URL {
        stop()
        return try await ensureStarted()
    }

    private func resolvePythonExecutable() throws -> URL {
        if let bundlePath = Bundle.main.path(forResource: "python", ofType: nil, inDirectory: "Runtime") {
            return URL(fileURLWithPath: bundlePath)
        }

        let cwd = FileManager.default.currentDirectoryPath
        let candidates = [
            "\(cwd)/.venv312/bin/python",
            "\(cwd)/.venv-macos/bin/python",
            "\(cwd)/venv/bin/python",
            "/opt/homebrew/bin/python3.12",
            "/opt/homebrew/bin/python3",
            "/usr/bin/python3"
        ]

        for candidate in candidates where FileManager.default.isExecutableFile(atPath: candidate) {
            return URL(fileURLWithPath: candidate)
        }

        throw NSError(domain: "Backend", code: 1, userInfo: [NSLocalizedDescriptionKey: "No Python interpreter found"]) 
    }

    private func resolveBackendScriptPath() throws -> String {
        if let bundlePath = Bundle.main.path(forResource: "backend_api", ofType: "py", inDirectory: "Backend") {
            return bundlePath
        }

        let cwd = FileManager.default.currentDirectoryPath
        let candidate = "\(cwd)/backend_api.py"
        if FileManager.default.fileExists(atPath: candidate) {
            return candidate
        }

        throw NSError(domain: "Backend", code: 2, userInfo: [NSLocalizedDescriptionKey: "backend_api.py not found"]) 
    }

    private func readStartupLine(from handle: FileHandle) async throws -> Data {
        var buffer = Data()
        let timeoutSeconds = 8.0
        let start = Date()

        while Date().timeIntervalSince(start) < timeoutSeconds {
            let chunk = try handle.read(upToCount: 1) ?? Data()
            if chunk.isEmpty {
                try await Task.sleep(for: .milliseconds(10))
                continue
            }

            if chunk == Data([0x0A]) { // newline
                return buffer
            }
            buffer.append(chunk)
        }

        throw NSError(domain: "Backend", code: 3, userInfo: [NSLocalizedDescriptionKey: "Backend startup timed out"]) 
    }

    private func parseStartupURL(from data: Data) throws -> URL {
        let json = try JSONSerialization.jsonObject(with: data, options: [])
        guard let dict = json as? [String: Any],
              let event = dict["event"] as? String,
              event == "server_started",
              let host = dict["host"] as? String,
              let port = dict["port"] as? Int,
              let url = URL(string: "http://\(host):\(port)")
        else {
            throw NSError(domain: "Backend", code: 4, userInfo: [NSLocalizedDescriptionKey: "Invalid backend startup payload"]) 
        }
        return url
    }
}
