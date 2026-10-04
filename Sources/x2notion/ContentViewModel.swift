import AppKit
import Foundation
import SwiftUI

enum ImportSourceMode: String, CaseIterable, Identifiable {
    case xAPI = "x_api"
    case xArchive = "x_archive"

    var id: String { rawValue }

    var title: String {
        switch self {
        case .xAPI: return "X API"
        case .xArchive: return "Local Archive"
        }
    }
}

@MainActor
final class ContentViewModel: ObservableObject {
    @Published var xBearerToken = ""
    @Published var notionToken = ""
    @Published var databaseURL = ""
    @Published var username = ""
    @Published var dateFrom = ""
    @Published var dateTo = ""
    @Published var sourceModeRaw = ImportSourceMode.xAPI.rawValue
    @Published var archivePath = ""
    @Published var selectionPolicyYAML = PolicyTemplate.defaultYAML

    @Published var logs: [String] = []
    @Published var isRunning = false
    @Published var statusText = "Idle"
    @Published var importedCount = 0
    @Published var skippedCount = 0
    @Published var alertMessage: String?
    @Published var policyValidationStatus = "Not validated"

    private var currentJobID: String?
    private var nextLogIndex = 0
    private var pollTask: Task<Void, Never>?

    init() {
        loadPersistedValues()
    }

    var sourceMode: ImportSourceMode {
        get { ImportSourceMode(rawValue: sourceModeRaw) ?? .xAPI }
        set { sourceModeRaw = newValue.rawValue }
    }

    var isArchiveMode: Bool {
        sourceMode == .xArchive
    }

    func browseArchiveFolder() {
        let panel = NSOpenPanel()
        panel.canChooseFiles = false
        panel.canChooseDirectories = true
        panel.allowsMultipleSelection = false
        panel.canCreateDirectories = false
        panel.prompt = "Select"
        panel.title = "Select X archive folder"

        if panel.runModal() == .OK, let url = panel.url {
            archivePath = url.path
        }
    }

    func startImport() {
        guard !isRunning else { return }
        let missing = missingFields()
        guard missing.isEmpty else {
            alertMessage = "Missing required fields: \(missing.joined(separator: ", "))"
            return
        }

        resetSessionLog()
        savePersistedValues()

        isRunning = true
        statusText = "Starting backend..."

        pollTask?.cancel()
        pollTask = Task {
            do {
                let baseURL = try await BackendProcessManager.shared.ensureStarted()
                try await validateSelectionPolicy(baseURL: baseURL)
                let databaseID = try await validateNotionURL(baseURL: baseURL)
                prependLog("Validated Notion URL: \(databaseID)")
                let jobID = try await runImport(baseURL: baseURL)
                currentJobID = jobID
                statusText = "Running"
                await pollJob(baseURL: baseURL, jobID: jobID)
            } catch {
                isRunning = false
                statusText = "Failed"
                alertMessage = readableError(error)
            }
        }
    }

    func cancelImport() {
        guard let jobID = currentJobID else { return }

        pollTask?.cancel()
        pollTask = Task {
            do {
                let baseURL = try await BackendProcessManager.shared.ensureStarted()
                var req = URLRequest(url: baseURL.appending(path: "/jobs/\(jobID)/cancel"))
                req.httpMethod = "POST"
                let (data, response) = try await URLSession.shared.data(for: req)
                guard !Task.isCancelled, currentJobID == jobID else { return }
                try ensureHTTP200(response: response, data: data)
                statusText = "Cancelling"
                await pollJob(baseURL: baseURL, jobID: jobID)
            } catch {
                guard !Task.isCancelled, currentJobID == jobID else { return }
                isRunning = false
                statusText = "Failed"
                alertMessage = readableError(error)
            }
        }
    }

    func restartBackend() {
        Task {
            do {
                _ = try await BackendProcessManager.shared.restart()
                await MainActor.run {
                    alertMessage = "Backend restarted"
                }
            } catch {
                await MainActor.run {
                    alertMessage = readableError(error)
                }
            }
        }
    }

    func validatePolicyFromUI() {
        Task {
            do {
                let baseURL = try await BackendProcessManager.shared.ensureStarted()
                try await validateSelectionPolicy(baseURL: baseURL)
            } catch {
                alertMessage = readableError(error)
            }
        }
    }

    func restoreDefaultPolicy() {
        selectionPolicyYAML = PolicyTemplate.defaultYAML
        policyValidationStatus = "Restored default"
        savePersistedValues()
    }

    func markPolicyNeedsValidation() {
        if policyValidationStatus == "Valid" {
            policyValidationStatus = "Not validated"
        }
    }

    var copyPolicyPayload: String {
        """
        \(PolicyTemplate.copyInstructions)

        --- BEGIN POLICY YAML ---
        \(selectionPolicyYAML)
        --- END POLICY YAML ---
        """
    }

    private func validateNotionURL(baseURL: URL) async throws -> String {
        let payload = ["database_url": databaseURL]
        let data = try jsonData(payload)

        var req = URLRequest(url: baseURL.appending(path: "/validate-notion-url"))
        req.httpMethod = "POST"
        req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        req.httpBody = data

        let (responseData, response) = try await URLSession.shared.data(for: req)
        try ensureHTTP200(response: response, data: responseData)

        return try JSONDecoder().decode(ValidateResponse.self, from: responseData).databaseID
    }

    private func validateSelectionPolicy(baseURL: URL) async throws {
        let payload = ["selection_policy_yaml": selectionPolicyYAML]
        var req = URLRequest(url: baseURL.appending(path: "/validate-selection-policy"))
        req.httpMethod = "POST"
        req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        req.httpBody = try jsonData(payload)

        let (responseData, response) = try await URLSession.shared.data(for: req)
        try ensureHTTP200(response: response, data: responseData)
        _ = try JSONDecoder().decode(ValidatePolicyResponse.self, from: responseData)
        policyValidationStatus = "Valid"
    }

    private func runImport(baseURL: URL) async throws -> String {
        let payload: [String: String] = [
            "notion_token": notionToken,
            "x_bearer_token": xBearerToken,
            "database_url": databaseURL,
            "username": username,
            "date_from": dateFrom,
            "date_to": dateTo,
            "selection_policy_yaml": selectionPolicyYAML,
            "source_mode": sourceMode.rawValue,
            "archive_path": archivePath
        ]

        var req = URLRequest(url: baseURL.appending(path: "/run-import"))
        req.httpMethod = "POST"
        req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        req.httpBody = try jsonData(payload)

        let (data, response) = try await URLSession.shared.data(for: req)
        try ensureHTTP200(response: response, data: data)

        return try JSONDecoder().decode(RunImportResponse.self, from: data).jobID
    }

    private func pollJob(baseURL: URL, jobID: String) async {
        while !Task.isCancelled {
            do {
                let status = try await fetchJobStatus(baseURL: baseURL, jobID: jobID, sinceIndex: nextLogIndex)
                guard !Task.isCancelled, currentJobID == jobID else { return }
                prependLogs(status.progressLogs)
                nextLogIndex = status.nextLogIndex

                switch status.state {
                case "queued":
                    statusText = "Queued"
                case "running":
                    statusText = "Running"
                case "succeeded":
                    importedCount = status.result?.imported ?? 0
                    skippedCount = status.result?.skipped ?? 0
                    statusText = "Done"
                    isRunning = false
                    currentJobID = nil
                    return
                case "failed":
                    statusText = "Failed"
                    isRunning = false
                    currentJobID = nil
                    alertMessage = status.error ?? "Import failed"
                    return
                case "cancelled":
                    statusText = "Cancelled"
                    isRunning = false
                    currentJobID = nil
                    return
                default:
                    statusText = "Unknown"
                }
            } catch {
                guard !Task.isCancelled, currentJobID == jobID else { return }
                statusText = "Failed"
                isRunning = false
                currentJobID = nil
                alertMessage = readableError(error)
                return
            }

            try? await Task.sleep(for: .seconds(1))
        }
    }

    private func fetchJobStatus(baseURL: URL, jobID: String, sinceIndex: Int) async throws -> JobStatus {
        var comps = URLComponents(url: baseURL.appending(path: "/jobs/\(jobID)"), resolvingAgainstBaseURL: false)
        comps?.queryItems = [URLQueryItem(name: "since_index", value: String(sinceIndex))]

        guard let url = comps?.url else {
            throw NSError(domain: "UI", code: 10, userInfo: [NSLocalizedDescriptionKey: "Invalid status URL"])
        }

        let (data, response) = try await URLSession.shared.data(from: url)
        try ensureHTTP200(response: response, data: data)
        return try JSONDecoder().decode(JobStatus.self, from: data)
    }

    private func ensureHTTP200(response: URLResponse, data: Data) throws {
        guard let http = response as? HTTPURLResponse else {
            throw NSError(domain: "UI", code: 11, userInfo: [NSLocalizedDescriptionKey: "Invalid server response"])
        }

        guard (200..<300).contains(http.statusCode) else {
            if let apiError = try? JSONDecoder().decode(APIErrorResponse.self, from: data) {
                throw NSError(domain: "UI", code: http.statusCode, userInfo: [NSLocalizedDescriptionKey: apiError.error])
            }
            throw NSError(domain: "UI", code: http.statusCode, userInfo: [NSLocalizedDescriptionKey: "Request failed with status \(http.statusCode)"])
        }
    }

    private func jsonData(_ payload: [String: String]) throws -> Data {
        try JSONSerialization.data(withJSONObject: payload, options: [])
    }

    private func missingFields() -> [String] {
        var missing: [String] = []
        if notionToken.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty { missing.append("Notion Token") }
        if databaseURL.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty { missing.append("Notion Database URL") }
        if isArchiveMode {
            if archivePath.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
                missing.append("Archive Folder")
            }
        } else {
            if xBearerToken.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty { missing.append("X Bearer Token") }
            if username.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty { missing.append("X Username") }
        }
        return missing
    }

    private func savePersistedValues() {
        let defaults = UserDefaults.standard
        defaults.set(databaseURL, forKey: "database_url")
        defaults.set(username, forKey: "username")
        defaults.set(dateFrom, forKey: "date_from")
        defaults.set(dateTo, forKey: "date_to")
        defaults.set(sourceMode.rawValue, forKey: "source_mode")
        defaults.set(archivePath, forKey: "archive_path")
        defaults.set(selectionPolicyYAML, forKey: "selection_policy_yaml")

        try? KeychainStore.set(xBearerToken, for: "x_bearer_token")
        try? KeychainStore.set(notionToken, for: "notion_token")
    }

    private func loadPersistedValues() {
        let defaults = UserDefaults.standard
        databaseURL = defaults.string(forKey: "database_url") ?? ""
        username = defaults.string(forKey: "username") ?? ""
        dateFrom = defaults.string(forKey: "date_from") ?? ""
        dateTo = defaults.string(forKey: "date_to") ?? ""
        sourceModeRaw = defaults.string(forKey: "source_mode") ?? ImportSourceMode.xAPI.rawValue
        archivePath = defaults.string(forKey: "archive_path") ?? ""
        selectionPolicyYAML = defaults.string(forKey: "selection_policy_yaml") ?? PolicyTemplate.defaultYAML

        xBearerToken = KeychainStore.get("x_bearer_token")
        notionToken = KeychainStore.get("notion_token")

        logs = []
    }

    private func resetSessionLog() {
        logs = []
        nextLogIndex = 0
        importedCount = 0
        skippedCount = 0
    }

    private func prependLog(_ line: String) {
        logs.insert(line, at: 0)
    }

    private func prependLogs(_ lines: [String]) {
        guard !lines.isEmpty else { return }
        // Preserve incoming chronological order while keeping newest batch at the top.
        logs.insert(contentsOf: lines.reversed(), at: 0)
    }

    private func readableError(_ error: Error) -> String {
        (error as NSError).localizedDescription
    }
}
