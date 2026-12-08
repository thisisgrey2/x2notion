import Foundation

struct ImportBackend {
    let baseURL: URL

    func validatePolicy(_ yaml: String) async throws {
        let _: ValidatePolicyResponse = try await post("/validate-selection-policy", body: ["selection_policy_yaml": yaml])
    }

    func validateNotionURL(_ url: String) async throws -> String {
        let result: ValidateResponse = try await post("/validate-notion-url", body: ["database_url": url])
        return result.databaseID
    }

    func start(_ settings: ImportSettings, dryRun: Bool = false) async throws -> String {
        var body: [String: Any] = settings.requestBody
        body["dry_run"] = dryRun
        let result: RunImportResponse = try await post("/run-import", body: body)
        return result.jobID
    }

    func cancel(_ jobID: String) async throws {
        let _: [String: String] = try await post("/jobs/\(jobID)/cancel")
    }

    func status(_ jobID: String, sinceIndex: Int) async throws -> JobStatus {
        let url = baseURL.appending(path: "/jobs/\(jobID)").appending(
            queryItems: [URLQueryItem(name: "since_index", value: String(sinceIndex))]
        )
        return try await send(URLRequest(url: url))
    }

    private func post<Response: Decodable>(_ path: String, body: [String: Any]? = nil) async throws -> Response {
        var request = URLRequest(url: baseURL.appending(path: path))
        request.httpMethod = "POST"
        if let body {
            request.setValue("application/json", forHTTPHeaderField: "Content-Type")
            request.httpBody = try JSONSerialization.data(withJSONObject: body)
        }
        return try await send(request)
    }

    private func send<Response: Decodable>(_ request: URLRequest) async throws -> Response {
        let (data, response) = try await URLSession.shared.data(for: request)
        guard let response = response as? HTTPURLResponse else {
            throw URLError(.badServerResponse)
        }
        guard (200..<300).contains(response.statusCode) else {
            let message = (try? JSONDecoder().decode(APIErrorResponse.self, from: data).error)
                ?? "Request failed with status \(response.statusCode)"
            throw NSError(domain: "Import", code: response.statusCode, userInfo: [NSLocalizedDescriptionKey: message])
        }
        return try JSONDecoder().decode(Response.self, from: data)
    }
}
