import Foundation

struct ImportResult: Codable {
    let userID: String
    let imported: Int
    let skipped: Int

    enum CodingKeys: String, CodingKey {
        case userID = "user_id"
        case imported
        case skipped
    }
}

struct JobStatus: Codable {
    let jobID: String
    let state: String
    let progressLogs: [String]
    let nextLogIndex: Int
    let result: ImportResult?
    let error: String?

    enum CodingKeys: String, CodingKey {
        case jobID = "job_id"
        case state
        case progressLogs = "progress_logs"
        case nextLogIndex = "next_log_index"
        case result
        case error
    }
}

struct RunImportResponse: Codable {
    let jobID: String

    enum CodingKeys: String, CodingKey {
        case jobID = "job_id"
    }
}

struct ValidateResponse: Codable {
    let databaseID: String

    enum CodingKeys: String, CodingKey {
        case databaseID = "database_id"
    }
}

struct ValidatePolicyResponse: Codable {
    let ok: Bool
}

struct DefaultPolicyResponse: Codable {
    let selectionPolicyYAML: String

    enum CodingKeys: String, CodingKey {
        case selectionPolicyYAML = "selection_policy_yaml"
    }
}

struct APIErrorResponse: Codable, Error {
    let error: String
}
