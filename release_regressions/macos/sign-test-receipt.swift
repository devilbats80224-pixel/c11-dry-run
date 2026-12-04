// Deterministic public fixture. Never used for real receipt issuance.
import CryptoKit
import Foundation

let key = try Curve25519.Signing.PrivateKey(rawRepresentation: Data(repeating: 25, count: 32))
let value = if CommandLine.arguments.dropFirst() == ["pin"] {
    key.publicKey.rawRepresentation
} else {
    try key.signature(for: FileHandle.standardInput.readDataToEndOfFile())
}
print(value.map { String(format: "%02x", $0) }.joined())
