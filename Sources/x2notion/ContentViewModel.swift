import AppKit
import Foundation
import SwiftUI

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
        var saved = ImportSettings.loadSavedValues()
        try? saved.loadCredentials()
        databaseURL = saved.databaseURL
        username = saved.username
        dateFrom = saved.dateFrom
        dateTo = saved.dateTo
        sourceMode = saved.sourceMode
        archivePath = saved.archivePath
        selectionPolicyYAML = saved.policyYAML
        xBearerToken = saved.xBearerToken
        notionToken = saved.notionToken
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
        let settings = importSettings
        let missing = settings.missingFields
        guard missing.isEmpty else {
            alertMessage = "Missing required fields: \(missing.joined(separator: ", "))"
            return
        }

        resetSessionLog()
        settings.save()

        isRunning = true
        statusText = "Starting backend..."

        pollTask?.cancel()
        pollTask = Task {
            do {
                let backend = ImportBackend(baseURL: try await BackendProcessManager.shared.ensureStarted())
                try await backend.validatePolicy(settings.policyYAML)
                policyValidationStatus = "Valid"
                let databaseID = try await backend.validateNotionURL(settings.databaseURL)
                prependLog("Validated Notion URL: \(databaseID)")
                let jobID = try await backend.start(settings)
                currentJobID = jobID
                statusText = "Running"
                await pollJob(backend: backend, jobID: jobID)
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
                let backend = ImportBackend(baseURL: try await BackendProcessManager.shared.ensureStarted())
                try await backend.cancel(jobID)
                guard !Task.isCancelled, currentJobID == jobID else { return }
                statusText = "Cancelling"
                await pollJob(backend: backend, jobID: jobID)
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
                let backend = ImportBackend(baseURL: try await BackendProcessManager.shared.ensureStarted())
                try await backend.validatePolicy(selectionPolicyYAML)
                policyValidationStatus = "Valid"
            } catch {
                alertMessage = readableError(error)
            }
        }
    }

    func restoreDefaultPolicy() {
        selectionPolicyYAML = PolicyTemplate.defaultYAML
        policyValidationStatus = "Restored default"
        importSettings.save()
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

    private func pollJob(backend: ImportBackend, jobID: String) async {
        while !Task.isCancelled {
            do {
                let status = try await backend.status(jobID, sinceIndex: nextLogIndex)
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

    private var importSettings: ImportSettings {
        ImportSettings(
            databaseURL: databaseURL,
            username: username,
            dateFrom: dateFrom,
            dateTo: dateTo,
            sourceMode: sourceMode,
            archivePath: archivePath,
            policyYAML: selectionPolicyYAML,
            xBearerToken: xBearerToken,
            notionToken: notionToken
        )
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
