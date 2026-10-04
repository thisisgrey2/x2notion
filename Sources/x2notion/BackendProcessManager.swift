import Foundation
import Darwin

actor BackendProcessManager {
    static let shared = BackendProcessManager()

    private var process: Process?
    private var baseURL: URL?
    private var stderrPipe: Pipe?
    private var startupTask: Task<URL, Error>?
    private var startupID: UUID?

    func ensureStarted() async throws -> URL {
        if let url = baseURL, process?.isRunning == true {
            return url
        }
        if let startupTask {
            return try await startupTask.value
        }

        stopProcess()
        let id = UUID()
        let task = Task { try await self.startBackend() }
        startupID = id
        startupTask = task
        defer {
            if startupID == id {
                startupTask = nil
                startupID = nil
            }
        }
        return try await task.value
    }

    private func startBackend() async throws -> URL {
        let process = Process()
        let stdout = Pipe()
        let stderr = Pipe()

        process.standardOutput = stdout
        process.standardError = stderr
        process.executableURL = try resolvePythonExecutable()
        // Keep Python from writing bytecode caches inside the signed app bundle.
        process.arguments = ["-B", try resolveBackendScriptPath(), "--host", "127.0.0.1", "--port", "0"]

        try process.run()

        self.process = process
        self.stderrPipe = stderr
        stderr.fileHandleForReading.readabilityHandler = { handle in
            // Drain stderr so an error-heavy backend cannot fill its pipe and block.
            _ = handle.availableData
        }

        do {
            let startupData = try await readStartupLine(from: stdout.fileHandleForReading)
            try Task.checkCancellation()
            let startupURL = try parseStartupURL(from: startupData)

            self.baseURL = startupURL
            return startupURL
        } catch {
            if self.process === process {
                stopProcess()
            }
            throw error
        }
    }

    func stop() {
        startupTask?.cancel()
        startupTask = nil
        startupID = nil
        stopProcess()
    }

    private func stopProcess() {
        stderrPipe?.fileHandleForReading.readabilityHandler = nil
        stderrPipe = nil
        if process?.isRunning == true {
            process?.terminate()
        }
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

    private func readStartupLine(from handle: FileHandle, timeoutSeconds: Double = 8.0) async throws -> Data {
        var buffer = Data()
        let start = Date()
        let descriptor = handle.fileDescriptor
        let originalFlags = fcntl(descriptor, F_GETFL)
        guard originalFlags != -1, fcntl(descriptor, F_SETFL, originalFlags | O_NONBLOCK) != -1 else {
            throw NSError(domain: NSPOSIXErrorDomain, code: Int(errno))
        }
        defer { _ = fcntl(descriptor, F_SETFL, originalFlags) }
        var bytes = [UInt8](repeating: 0, count: 4096)

        while Date().timeIntervalSince(start) < timeoutSeconds {
            try Task.checkCancellation()
            let count = bytes.withUnsafeMutableBytes { raw in
                Darwin.read(descriptor, raw.baseAddress, raw.count)
            }
            if count < 0 {
                let code = errno
                if code == EINTR { continue }
                guard code == EAGAIN || code == EWOULDBLOCK else {
                    throw NSError(domain: NSPOSIXErrorDomain, code: Int(code))
                }
                try await Task.sleep(for: .milliseconds(20))
                continue
            }
            guard count > 0 else {
                throw NSError(domain: "Backend", code: 5, userInfo: [NSLocalizedDescriptionKey: "Backend exited before startup completed"])
            }
            buffer.append(contentsOf: bytes.prefix(count))
            if let newline = buffer.firstIndex(of: 0x0A) {
                return Data(buffer[..<newline])
            }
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
