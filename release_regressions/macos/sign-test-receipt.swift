// Deterministic public fixture. Never used for real receipt issuance.
import CryptoKit
import Foundation

let args = Array(CommandLine.arguments.dropFirst())
let key = try Curve25519.Signing.PrivateKey(
    rawRepresentation: Data(repeating: args.first == "policy" ? 26 : 25, count: 32))
let value = if args.last == "pin" {
    key.publicKey.rawRepresentation
} else {
    try key.signature(for: FileHandle.standardInput.readDataToEndOfFile())
}
print(value.map { String(format: "%02x", $0) }.joined())
