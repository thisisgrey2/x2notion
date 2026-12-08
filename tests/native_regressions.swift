// Appended to production source by test_native_regressions.py.
extension BackendProcessManager {
    func testStartupReads() async throws {
        let complete = Pipe()
        try complete.fileHandleForWriting.write(contentsOf: Data("hello\n".utf8))
        let line = try await readStartupLine(from: complete.fileHandleForReading)
        precondition(String(data: line, encoding: .utf8) == "hello")

        let silent = Pipe()
        let start = Date()
        do {
            _ = try await readStartupLine(from: silent.fileHandleForReading, timeoutSeconds: 0.15)
            preconditionFailure("Silent backend must time out")
        } catch {
            precondition((error as NSError).code == 3)
            precondition(Date().timeIntervalSince(start) < 1)
        }
        // The writer must remain open throughout the timeout test.
        try silent.fileHandleForWriting.close()

        let closed = Pipe()
        try closed.fileHandleForWriting.close()
        do {
            _ = try await readStartupLine(from: closed.fileHandleForReading)
            preconditionFailure("Closed backend must report startup failure")
        } catch {
            precondition((error as NSError).code == 5)
        }

        let cancelled = Pipe()
        let task = Task { try await self.readStartupLine(from: cancelled.fileHandleForReading) }
        try await Task.sleep(for: .milliseconds(30))
        task.cancel()
        do {
            _ = try await task.value
            preconditionFailure("Cancelled startup must stop")
        } catch is CancellationError {}
        try cancelled.fileHandleForWriting.close()
    }
}

final class RegressionURLProtocol: URLProtocol, @unchecked Sendable {
    override class func canInit(with request: URLRequest) -> Bool {
        request.url?.host == "regression.invalid"
    }
    override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
    override func startLoading() {
        let hostPath = request.url!.path
        if hostPath.contains("error") {
            client?.urlProtocol(self, didFailWithError: URLError(.cannotConnectToHost))
            return
        }
        // Delay delivery so the test can cancel or replace the active job first.
        DispatchQueue.global().asyncAfter(deadline: .now() + 0.15) { [self] in
            let state = hostPath.contains("cancelled") ? "cancelled" : "succeeded"
            let data = Data("""
            {"job_id":"job","state":"\(state)","progress_logs":[],"next_log_index":0,
             "result":{"user_id":"123","imported":2,"skipped":3},"error":null}
            """.utf8)
            let response = HTTPURLResponse(url: request.url!, statusCode: 200,
                                           httpVersion: nil, headerFields: nil)!
            client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
            client?.urlProtocol(self, didLoad: data)
            client?.urlProtocolDidFinishLoading(self)
        }
    }
    override func stopLoading() {}
}

extension ContentViewModel {
    static func testPolling() async throws {
        URLProtocol.registerClass(RegressionURLProtocol.self)
        defer { URLProtocol.unregisterClass(RegressionURLProtocol.self) }
        let url = URL(string: "http://regression.invalid")!
        let model = ContentViewModel()
        model.currentJobID = "job"
        model.isRunning = true
        model.statusText = "Running"

        let oldPoll = Task { await model.pollJob(backend: ImportBackend(baseURL: url), jobID: "job") }
        try await Task.sleep(for: .milliseconds(30))
        oldPoll.cancel()
        await oldPoll.value
        precondition(model.isRunning && model.currentJobID == "job")
        precondition(model.statusText == "Running" && model.alertMessage == nil)

        await model.pollJob(backend: ImportBackend(baseURL: url), jobID: "job")
        precondition(!model.isRunning && model.currentJobID == nil)
        precondition(model.statusText == "Done")
        precondition(model.importedCount == 2 && model.skippedCount == 3)

        model.currentJobID = "cancelled"
        model.isRunning = true
        await model.pollJob(backend: ImportBackend(baseURL: url), jobID: "cancelled")
        precondition(model.statusText == "Cancelled" && !model.isRunning)

        model.currentJobID = "job"
        model.isRunning = true
        model.statusText = "Running"
        let obsoletePoll = Task { await model.pollJob(backend: ImportBackend(baseURL: url), jobID: "job") }
        try await Task.sleep(for: .milliseconds(30))
        model.currentJobID = "replacement"
        await obsoletePoll.value
        precondition(model.isRunning && model.currentJobID == "replacement")
        precondition(model.statusText == "Running")

        model.currentJobID = "error"
        await model.pollJob(backend: ImportBackend(baseURL: url), jobID: "error")
        precondition(model.statusText == "Failed" && !model.isRunning)
        precondition(model.alertMessage != nil && model.currentJobID == nil)
    }
}

@main struct NativeRegressionProbe {
    static func main() async throws {
        try await BackendProcessManager.shared.testStartupReads()
        // Concurrent startup calls must share one process and endpoint.
        async let first = BackendProcessManager.shared.ensureStarted()
        async let second = BackendProcessManager.shared.ensureStarted()
        let (firstURL, secondURL) = try await (first, second)
        precondition(firstURL == secondURL)
        let (data, _) = try await URLSession.shared.data(from: firstURL.appending(path: "/health"))
        let health = try JSONSerialization.jsonObject(with: data) as! [String: String]
        precondition(health["status"] == "ok")
        await BackendProcessManager.shared.stop()
        let saved = ImportSettings(dateFrom: "2026-11-01", dateTo: "2026-11-30")
        let defaults = try ImportCommand.Options([]).applying(to: saved)
        precondition(defaults.dateFrom == saved.dateFrom && defaults.dateTo == saved.dateTo)
        let options = try ImportCommand.Options(["--to", "2026-12-08", "--dry-run"])
        let overrides = try options.applying(to: saved)
        precondition(options.dryRun && overrides.dateFrom == saved.dateFrom && overrides.dateTo == "2026-12-08")
        let now = ISO8601DateFormatter().date(from: "2027-01-15T12:00:00Z")!
        let previous = try ImportCommand.Options(["--previous-month"]).applying(to: saved, now: now)
        precondition(previous.dateFrom == "2026-12" && previous.dateTo == "2026-12")
        try await ContentViewModel.testPolling()
        print("Native regression checks passed")
    }
}
