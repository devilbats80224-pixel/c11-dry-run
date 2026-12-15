// Validation-only native probe. No installed mode, signing, registry or keychain.
import CoreFoundation
import CryptoKit
import Foundation

enum Invalid: Error { case envelope }
typealias Record = [String: Any]

func hex(_ data: some Sequence<UInt8>) -> String { data.map { String(format: "%02x", $0) }.joined() }
func isHex(_ s: String, _ n: Int) -> Bool {
    s.utf8.count == n && s.utf8.allSatisfy { (48...57).contains($0) || (97...102).contains($0) }
}
func bytes(_ s: String, limit: Int) throws -> Data {
    guard s.utf8.count <= limit * 2, s.utf8.count.isMultiple(of: 2), isHex(s, s.utf8.count) else {
        throw Invalid.envelope
    }
    let input = Array(s.utf8)
    func value(_ c: UInt8) -> UInt8 { c <= 57 ? c - 48 : c - 87 }
    return Data(stride(from: 0, to: input.count, by: 2).map { value(input[$0]) * 16 + value(input[$0+1]) })
}
func number(_ x: Any?) -> UInt64? {
    guard let n = x as? NSNumber, CFGetTypeID(n) != CFBooleanGetTypeID(),
          let v = UInt64(n.stringValue), String(v) == n.stringValue else { return nil }
    return v
}
func encoded(_ d: Record) throws -> Data {
    try JSONSerialization.data(withJSONObject: d, options: [.sortedKeys, .withoutEscapingSlashes])
}
func record(_ data: Data) throws -> Record {
    guard (1...8192).contains(data.count),
          let d = try JSONSerialization.jsonObject(with: data) as? Record,
          try encoded(d) == data else { throw Invalid.envelope }
    return d
}
func validateScope(_ s: Record) throws {
    let pins = ["old_snapshot_receipt_sha", "new_volume_identity", "native_row_zero_proof_sha", "publication_binding"]
    let roles = ["ledger_identity", "lock_identity", "archive_identity"]
    guard Set(s.keys) == Set(pins + roles + ["mode","dry_run","wallet_usdt","generation_floor"]),
          let dry = s["dry_run"] as? NSNumber,
          CFGetTypeID(dry) == CFBooleanGetTypeID(), dry.boolValue,
          s["mode"] as? String == "FRESH_PAPER_EPOCH_V1", number(s["wallet_usdt"]) == 1000,
          let floor = number(s["generation_floor"]), floor > 0, floor < (1 << 53),
          pins.allSatisfy({ (s[$0] as? String).map { isHex($0,64) } ?? false }) else { throw Invalid.envelope }
    let ids = try roles.map { k -> [UInt64] in
        guard let pair = s[k] as? [Any], pair.count == 2,
              let dev = number(pair[0]), let inode = number(pair[1]), dev > 0, inode > 0 else {
            throw Invalid.envelope
        }
        return [dev, inode]
    }
    guard Set(ids).count == 3, Set(ids.map { $0[0] }).count == 1 else { throw Invalid.envelope }
}
func validate(_ raw: Data, now: UInt64) throws {
    let digests = ["candidate_runtime","catalog_digest","ci_evidence","owner_nonce","policy_digest"]
    let binding = Set(digests + ["rollback_image","policy_revision"])
    let envelope = try record(raw)
    guard Set(envelope.keys) == ["schema","release_pin","expected","ticket_hex"],
          envelope["schema"] as? String == "C11_FRESH_EPOCH_ENVELOPE_PREFLIGHT_V1",
          let pin = envelope["release_pin"] as? String, pin.hasPrefix("04"), isHex(pin,130),
          let wire = envelope["ticket_hex"] as? String,
          let expected = envelope["expected"] as? Record,
          Set(expected.keys) == binding.union(["scope"]),
          let scope = expected["scope"] as? Record else { throw Invalid.envelope }
    try validateScope(scope)
    let pub = try bytes(pin,limit:65)
    _ = try P256.Signing.PublicKey(x963Representation: pub)
    let ticket = try record(bytes(wire,limit:4096))
    guard Set(ticket.keys) == binding.union(["schema","operation","issuer","scope_digest","issued_ms","expires_ms"]),
          ticket["schema"] as? String == "C11_PAPER_FRESH_EPOCH_RELEASE_V1",
          ticket["operation"] as? String == "paper_only_fresh_epoch",
          ticket["issuer"] as? String == hex(SHA256.hash(data: pub)),
          ticket["scope_digest"] as? String == hex(SHA256.hash(data: try encoded(scope))),
          let issued = number(ticket["issued_ms"]), let expires = number(ticket["expires_ms"]),
          issued <= now, now < expires, expires - issued <= 120_000,
          let rev = number(ticket["policy_revision"]), rev > 0, rev < (1 << 53),
          rev == number(expected["policy_revision"]),
          let rollback = ticket["rollback_image"] as? String, rollback.hasPrefix("sha256:"),
          isHex(String(rollback.dropFirst(7)),64), rollback == expected["rollback_image"] as? String,
          digests.allSatisfy({ k in
              guard let v = ticket[k] as? String else { return false }
              return isHex(v,64) && v == expected[k] as? String
          })
    else { throw Invalid.envelope }
}

do {
    guard CommandLine.arguments == [CommandLine.arguments[0], "--validate-test-envelope"],
          let input = try FileHandle.standardInput.read(upToCount:8193),
          (try FileHandle.standardInput.read(upToCount:1) ?? Data()).isEmpty
    else { throw Invalid.envelope }
    try validate(input, now: 1000)
    print("C11_FRESH_EPOCH_ENVELOPE_PASS_NOT_AUTHORIZED")
} catch {
    FileHandle.standardError.write(Data("C11_FRESH_EPOCH_NATIVE_ENVELOPE_REFUSED\n".utf8))
    exit(2)
}
