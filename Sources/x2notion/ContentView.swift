import AppKit
import SwiftUI

struct ContentView: View {
    @StateObject private var model = ContentViewModel()
    @Environment(\.colorScheme) private var colorScheme

    var body: some View {
        ZStack {
            appBackground
                .ignoresSafeArea()
            mainCard
        }
        .frame(minWidth: 1180, minHeight: 680)
        .alert("Error", isPresented: Binding(
            get: { model.alertMessage != nil },
            set: { showing in
                if !showing { model.alertMessage = nil }
            }
        )) {
            Button("OK", role: .cancel) {}
        } message: {
            Text(model.alertMessage ?? "")
        }
    }

    private var mainCard: some View {
        HStack(alignment: .top, spacing: 24) {
            leftSection
                .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)

            Divider()

            rightSection
                .frame(minWidth: 328, maxWidth: 328, maxHeight: .infinity, alignment: .topLeading)
        }
        .padding(32)
        .frame(minWidth: 1051, minHeight: 645)
        .background(cardBackground)
        .overlay(
            RoundedRectangle(cornerRadius: 14)
                .stroke(cardBorder, lineWidth: 1)
        )
        .clipShape(RoundedRectangle(cornerRadius: 14))
        .shadow(color: Color.black.opacity(0.12), radius: 22, x: 0, y: 12)
    }

    private var leftSection: some View {
            VStack(alignment: .leading, spacing: 16) {
                VStack(alignment: .leading, spacing: 6) {
                Text("x2notion")
                    .font(.system(size: 32, weight: .bold))
                Text("X API only returns recent tweets on this plan. Older tweets may not be available here.")
                    .font(.system(size: 14))
                    .foregroundStyle(.secondary)
                }

                Picker("Source", selection: $model.sourceModeRaw) {
                    ForEach(ImportSourceMode.allCases) { mode in
                        Text(mode.title).tag(mode.rawValue)
                    }
                }
                .pickerStyle(.segmented)

                HStack(spacing: 10) {
                    TextField("Archive folder path", text: $model.archivePath)
                        .textFieldStyle(.roundedBorder)
                        .disabled(true)
                    Button("Browse…") {
                        model.browseArchiveFolder()
                    }
                    .buttonStyle(.bordered)
                }
                .opacity(model.isArchiveMode ? 1 : 0.45)
                .disabled(!model.isArchiveMode)

                fieldRow(
                    leftLabel: "X Bearer Token",
                    leftText: $model.xBearerToken,
                    leftSecure: true,
                    leftEnabled: !model.isArchiveMode,
                    rightLabel: "Notion Token",
                    rightText: $model.notionToken,
                    rightSecure: true,
                    rightEnabled: true
                )
                fieldRow(
                    leftLabel: "Notion Database URL",
                    leftText: $model.databaseURL,
                    rightLabel: "X Username to archive",
                    rightText: $model.username,
                    rightEnabled: !model.isArchiveMode
                )
                fieldRow(
                    leftLabel: "From (YYYY or YYYY-MM or YYYY-MM-DD)",
                    leftText: $model.dateFrom,
                    rightLabel: "To (YYYY or YYYY-MM or YYYY-MM-DD)",
                rightText: $model.dateTo
            )

            HStack(spacing: 10) {
                Button("Run Import") {
                    model.startImport()
                }
                .buttonStyle(.borderedProminent)
                .disabled(model.isRunning)

                Button("Cancel") {
                    model.cancelImport()
                }
                .buttonStyle(.bordered)
                .disabled(!model.isRunning)
            }
            .controlSize(.small)

            HStack(spacing: 16) {
                statusItem("Status: \(model.statusText)")
                statusItem("Imported: \(model.importedCount)")
                statusItem("Skipped: \(model.skippedCount)")
                statusItem("Policy: \(model.policyValidationStatus)")
            }

            Text("Console Log")
                .font(.system(size: 17, weight: .bold))

            ScrollView {
                LazyVStack(alignment: .leading, spacing: 4) {
                    ForEach(Array(model.logs.enumerated()), id: \.offset) { _, line in
                        Text(line)
                            .font(.system(size: 12, design: .monospaced))
                            .foregroundStyle(logTextColor)
                            .frame(maxWidth: .infinity, alignment: .leading)
                    }
                }
            }
            .frame(maxWidth: .infinity, minHeight: 172, maxHeight: .infinity)
            .padding(10)
            .background(consoleBackground)
            .overlay(
                RoundedRectangle(cornerRadius: 10)
                    .stroke(panelBorder, lineWidth: 1)
            )
            .clipShape(RoundedRectangle(cornerRadius: 10))
        }
    }

    private var rightSection: some View {
        VStack(alignment: .leading, spacing: 9) {
            Text("Selection Logic (YAML)")
                .font(.system(size: 17, weight: .bold))

            TextEditor(text: $model.selectionPolicyYAML)
                .font(.system(size: 12, design: .monospaced))
                .frame(maxWidth: .infinity, minHeight: 220, maxHeight: .infinity)
                .padding(10)
                .overlay(
                    RoundedRectangle(cornerRadius: 8)
                        .stroke(panelBorder, lineWidth: 1)
                )
                .onChange(of: model.selectionPolicyYAML) { _ in
                    model.markPolicyNeedsValidation()
                }

            HStack(spacing: 10) {
                Button("Validate") {
                    model.validatePolicyFromUI()
                }
                .buttonStyle(.bordered)
                .disabled(model.isRunning)

                Button("Restore Default") {
                    model.restoreDefaultPolicy()
                }
                .buttonStyle(.bordered)
                .disabled(model.isRunning)
            }
            .controlSize(.small)

            Text("How this works: the import behavior is fully controlled by this YAML policy. Keep key names unchanged, edit values, validate, then run.")
                .font(.system(size: 12))
                .foregroundStyle(.secondary)
                .fixedSize(horizontal: false, vertical: true)
        }
    }

    private func labeledField(
        _ label: String,
        text: Binding<String>,
        secure: Bool = false,
        enabled: Bool = true
    ) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(label)
                .font(.system(size: 13))
                .foregroundStyle(.secondary)
            if secure {
                SecureField(label, text: text)
                    .textFieldStyle(.roundedBorder)
                    .disabled(!enabled)
            } else {
                TextField(label, text: text)
                    .textFieldStyle(.roundedBorder)
                    .disabled(!enabled)
            }
        }
        .opacity(enabled ? 1 : 0.6)
    }

    private func fieldRow(
        leftLabel: String,
        leftText: Binding<String>,
        leftSecure: Bool = false,
        leftEnabled: Bool = true,
        rightLabel: String,
        rightText: Binding<String>,
        rightSecure: Bool = false,
        rightEnabled: Bool = true
    ) -> some View {
        HStack(spacing: 12) {
            labeledField(leftLabel, text: leftText, secure: leftSecure, enabled: leftEnabled)
                .frame(maxWidth: .infinity)
            labeledField(rightLabel, text: rightText, secure: rightSecure, enabled: rightEnabled)
                .frame(maxWidth: .infinity)
        }
    }

    private func statusItem(_ text: String) -> some View {
        Text(text)
            .font(.system(size: 13))
            .foregroundStyle(.secondary)
    }

    private var appBackground: Color {
        Color(nsColor: .windowBackgroundColor)
    }

    private var cardBackground: Color {
        Color(nsColor: .controlBackgroundColor)
    }

    private var cardBorder: Color {
        Color(nsColor: .separatorColor).opacity(colorScheme == .dark ? 0.9 : 0.6)
    }

    private var panelBorder: Color {
        Color(nsColor: .separatorColor).opacity(colorScheme == .dark ? 0.8 : 0.55)
    }

    private var consoleBackground: Color {
        colorScheme == .dark
            ? Color(nsColor: .textBackgroundColor)
            : Color(red: 0.93, green: 0.94, blue: 0.96)
    }

    private var logTextColor: Color {
        Color(nsColor: .textColor)
    }
}
