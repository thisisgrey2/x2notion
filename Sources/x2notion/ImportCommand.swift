import Foundation

enum ImportCommand {
    static let usage = """
        Usage: x2notion import [options]

        With no options, use the settings last saved by the app.
        Overrides apply only to this run. Credentials are read from Keychain.

          --from DATE         Start date (YYYY, YYYY-MM or YYYY-MM-DD)
          --to DATE           End date (YYYY, YYYY-MM or YYYY-MM-DD)
          --previous-month    Use the previous calendar month
          --source x-api|archive
          --archive-path PATH
          --username USER
          --database-url URL
          --policy-file PATH  Use YAML from this file
          --dry-run           Preview new entries without adding them to Notion
          --help              Show this message
        """

    struct Options {
        var values: [String: String] = [:]
        var previousMonth = false
        var dryRun = false

        init(_ arguments: [String]) throws {
            let valueOptions = ["--from", "--to", "--source", "--archive-path", "--username", "--database-url", "--policy-file"]
            var remaining = arguments.makeIterator()
            while let flag = remaining.next() {
                switch flag {
                case "--previous-month": previousMonth = true
                case "--dry-run": dryRun = true
                case let option where valueOptions.contains(option):
                    guard let value = remaining.next(), !value.hasPrefix("--"), !value.isEmpty else {
                        throw failure("Missing value for \(option).")
                    }
                    values[option] = value
                default: throw failure("Unknown option: \(flag).")
                }
            }
            if previousMonth && (values["--from"] != nil || values["--to"] != nil) {
                throw failure("Use --previous-month or explicit dates.")
            }
        }

        func applying(to saved: ImportSettings, now: Date = .now) throws -> ImportSettings {
            var settings = saved
            if previousMonth {
                let calendar = Calendar(identifier: .gregorian)
                guard let lastMonth = calendar.date(byAdding: .month, value: -1, to: now) else {
                    throw failure("Could not calculate the previous month.")
                }
                let parts = calendar.dateComponents([.year, .month], from: lastMonth)
                guard let year = parts.year, let month = parts.month else {
                    throw failure("Could not calculate the previous month.")
                }
                let date = String(format: "%04d-%02d", year, month)
                settings.dateFrom = date
                settings.dateTo = date
            }
            settings.dateFrom = values["--from"] ?? settings.dateFrom
            settings.dateTo = values["--to"] ?? settings.dateTo
            settings.username = values["--username"] ?? settings.username
            settings.databaseURL = values["--database-url"] ?? settings.databaseURL
            settings.archivePath = values["--archive-path"] ?? settings.archivePath
            if let source = values["--source"] {
                switch source {
                case "x-api": settings.sourceMode = .xAPI
                case "archive": settings.sourceMode = .xArchive
                default: throw failure("Source must be x-api or archive.")
                }
            }
            if let path = values["--policy-file"] {
                settings.policyYAML = try String(contentsOfFile: path, encoding: .utf8)
            }
            return settings
        }
    }

    static func run(_ arguments: [String]) async throws {
        if arguments.contains("--help") || arguments == ["-h"] {
            print(usage)
            return
        }
        let options = try Options(arguments)
        var settings = try options.applying(to: .loadSavedValues())
        try settings.loadCredentials(reportAccessError: true)
        let missing = settings.missingFields
        guard missing.isEmpty else {
            throw failure("Missing required settings: \(missing.joined(separator: ", ")).")
        }
        let backend = ImportBackend(baseURL: try await BackendProcessManager.shared.ensureStarted())
        let jobID = try await backend.start(settings, dryRun: options.dryRun)
        var logIndex = 0
        while true {
            let status = try await backend.status(jobID, sinceIndex: logIndex)
            for line in status.progressLogs { print(line) }
            logIndex = status.nextLogIndex
            switch status.state {
            case "queued", "running":
                try await Task.sleep(for: .seconds(1))
            case "succeeded":
                guard status.result != nil else { throw failure("The import returned no result.") }
                return
            default:
                throw failure(status.error ?? "Import ended with status \(status.state).")
            }
        }
    }

    private static func failure(_ message: String) -> NSError {
        NSError(domain: "x2notion", code: 1, userInfo: [NSLocalizedDescriptionKey: message])
    }
}
