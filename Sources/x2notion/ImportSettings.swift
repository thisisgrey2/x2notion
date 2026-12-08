import Foundation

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

struct ImportSettings {
    var databaseURL = ""
    var username = ""
    var dateFrom = ""
    var dateTo = ""
    var sourceMode = ImportSourceMode.xAPI
    var archivePath = ""
    var policyYAML = PolicyTemplate.defaultYAML
    var xBearerToken = ""
    var notionToken = ""

    private static var fields: [(String, WritableKeyPath<ImportSettings, String>)] {
        [
            ("database_url", \.databaseURL),
            ("username", \.username),
            ("date_from", \.dateFrom),
            ("date_to", \.dateTo),
            ("archive_path", \.archivePath),
            ("selection_policy_yaml", \.policyYAML)
        ]
    }

    private static let domains = ["com.local.x2notion", "com.local.xtonotionnative"]
    private static var settingsDomain: String {
        if let bundleID = Bundle.main.bundleIdentifier, domains.contains(bundleID) {
            return bundleID
        }
        return domains[0]
    }

    private static var defaults: UserDefaults {
        if Bundle.main.bundleIdentifier == settingsDomain { return .standard }
        return UserDefaults(suiteName: settingsDomain) ?? .standard
    }

    static func loadSavedValues() -> Self {
        var settings = Self()
        let domain = settingsDomain
        let defaults = Self.defaults
        let legacy = domains.first { $0 != domain }.flatMap { defaults.persistentDomain(forName: $0) }
        for (key, field) in fields {
            if let value = defaults.string(forKey: key) ?? legacy?[key] as? String {
                settings[keyPath: field] = value
            }
        }
        let mode = defaults.string(forKey: "source_mode") ?? legacy?["source_mode"] as? String
        settings.sourceMode = mode.flatMap(ImportSourceMode.init(rawValue:)) ?? .xAPI
        return settings
    }

    mutating func loadCredentials(reportAccessError: Bool = false) throws {
        if !reportAccessError || sourceMode == .xAPI {
            xBearerToken = try KeychainStore.get("x_bearer_token", reportAccessError: reportAccessError)
        }
        notionToken = try KeychainStore.get("notion_token", reportAccessError: reportAccessError)
    }

    func save() {
        let defaults = Self.defaults
        for (key, field) in Self.fields {
            defaults.set(self[keyPath: field], forKey: key)
        }
        defaults.set(sourceMode.rawValue, forKey: "source_mode")
        try? KeychainStore.set(xBearerToken, for: "x_bearer_token")
        try? KeychainStore.set(notionToken, for: "notion_token")
    }

    var missingFields: [String] {
        var required = [
            ("Notion Token", notionToken),
            ("Notion Database URL", databaseURL)
        ]
        switch sourceMode {
        case .xAPI:
            required += [("X Bearer Token", xBearerToken), ("X Username", username)]
        case .xArchive:
            required.append(("Archive Folder", archivePath))
        }
        return required.compactMap { label, value in
            value.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty ? label : nil
        }
    }

    var requestBody: [String: String] {
        [
            "notion_token": notionToken,
            "x_bearer_token": xBearerToken,
            "database_url": databaseURL,
            "username": username,
            "date_from": dateFrom,
            "date_to": dateTo,
            "selection_policy_yaml": policyYAML,
            "source_mode": sourceMode.rawValue,
            "archive_path": archivePath
        ]
    }
}
