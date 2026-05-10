// swift-tools-version: 6.0
import PackageDescription

let package = Package(
    name: "x2notion",
    platforms: [
        .macOS(.v13)
    ],
    products: [
        .executable(name: "x2notion", targets: ["x2notion"])
    ],
    targets: [
        .executableTarget(
            name: "x2notion",
            path: "Sources/x2notion"
        )
    ]
)
