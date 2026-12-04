// Read-only native adapter: verifies bytes against an independently supplied public pin.
// The caller must still verify the pin's provenance, receipt fields and current policy.
// No key storage, credential enrollment, signing or service startup in normal mode.
import CryptoKit
import Foundation

enum Denied: Error { case malformed, selfTest }
let limit = 24_576

func unhex(_ text: String, max: Int) throws -> Data {
    let bytes = Array(text.utf8)
    guard bytes.count <= max * 2, bytes.count % 2 == 0 else { throw Denied.malformed }
    func digit(_ c: UInt8) throws -> UInt8 {
        switch c {
        case 48...57: return c - 48
        case 97...102: return c - 87
        default: throw Denied.malformed
        }
    }
    return Data(try stride(from: 0, to: bytes.count, by: 2).map {
        try digit(bytes[$0]) * 16 + digit(bytes[$0 + 1])
    })
}

func valid(pin: Data, message: Data, signature: Data) -> Bool {
    do {
        switch pin.count {
        case 32:
            guard signature.count == 64 else { return false }
            let key = try Curve25519.Signing.PublicKey(rawRepresentation: pin)
            return key.isValidSignature(signature, for: message)
        case 65:
            guard pin.first == 4, (8...72).contains(signature.count) else { return false }
            let key = try P256.Signing.PublicKey(x963Representation: pin)
            let parsed = try P256.Signing.ECDSASignature(derRepresentation: signature)
            return parsed.derRepresentation == signature && key.isValidSignature(parsed, for: message)
        default: return false
        }
    } catch { return false }
}

func readRequest() throws -> (Data, Data, Data) {
    var bytes = Data()
    while bytes.count <= limit {
        let next = try FileHandle.standardInput.read(upToCount: min(4096, limit + 1 - bytes.count))
        guard let next = next, !next.isEmpty else { break }
        bytes.append(next)
    }
    guard bytes.count <= limit,
          let packet = try JSONSerialization.jsonObject(with: bytes) as? [String: String],
          Set(packet.keys) == Set(["pin", "message", "signature"]) else { throw Denied.malformed }
    let canonical = try JSONSerialization.data(withJSONObject: packet, options: [.sortedKeys])
    guard bytes == canonical else { throw Denied.malformed }
    return (try unhex(packet["pin"]!, max: 65), try unhex(packet["message"]!, max: 8192),
            try unhex(packet["signature"]!, max: 72))
}

func selfTest() throws {
    // RFC 8032 §7.1 test 1, public verification vector.
    let pin = try unhex("d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a", max: 32)
    let sig = try unhex("e5564300c360ac729086e2cc806e828a84877f1eb8e5d974d873e06522490155" +
                       "5fb8821590a33bacc61e39701cf9b46bd25bf5f0595bbe24655141438e7a100b", max: 72)
    let temporary = P256.Signing.PrivateKey()
    let other = P256.Signing.PrivateKey().publicKey.x963Representation
    let pub = temporary.publicKey.x963Representation
    let message = Data("isolated-test".utf8)
    let p256 = try temporary.signature(for: message).derRepresentation
    guard valid(pin: pin, message: Data(), signature: sig),
          !valid(pin: pin, message: Data([0]), signature: sig),
          valid(pin: pub, message: message, signature: p256),
          !valid(pin: other, message: message, signature: p256),
          !valid(pin: pub, message: message, signature: p256 + Data([0])) else { throw Denied.selfTest }
}

do {
    if CommandLine.arguments == [CommandLine.arguments[0], "--self-test"] {
        try selfTest()
        print("C11_MAC_VERIFY_FIXTURE_PASS")
    } else if CommandLine.arguments.count == 1 {
        let (pin, message, signature) = try readRequest()
        guard valid(pin: pin, message: message, signature: signature) else { throw Denied.malformed }
        print("C11_MAC_SIGNATURE_VALID_NOT_AUTHORIZATION")
    } else { throw Denied.malformed }
} catch {
    FileHandle.standardError.write(Data("C11_MAC_SIGNATURE_VERIFICATION_REFUSED\n".utf8))
    exit(2)
}
