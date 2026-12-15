// Offline native verification and ephemeral signing proof; no installed mode or keychain.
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

func validatedTicket(_ packet: Data, now: UInt64) throws -> (Record,Data,Data) {
    try validate(packet, now: now)
    let envelope = try record(packet)
    guard let wire=envelope["ticket_hex"] as? String, let pin=envelope["release_pin"] as? String
    else { throw Invalid.envelope }
    let ticket=try bytes(wire,limit:4096)
    return (try record(ticket),ticket,try bytes(pin,limit:65))
}

func exactFreshReleaseSignature(_ packet: Data, now: UInt64,
                                key: P256.Signing.PrivateKey) throws -> Data {
    let (_,ticket,pin)=try validatedTicket(packet,now:now)
    guard key.publicKey.x963Representation==pin else { throw Invalid.envelope }
    return try key.signature(for:ticket).derRepresentation
}

func exactFreshWitnessSignature(_ raw: Data, packet: Data, releaseSignature: Data,
                                policyPin: Data, challenge: String, now: UInt64,
                                key: P256.Signing.PrivateKey) throws -> Data {
    let (ticket,ticketBytes,releasePin)=try validatedTicket(packet,now:now)
    let release=try P256.Signing.PublicKey(x963Representation:releasePin)
    let releaseProof=try P256.Signing.ECDSASignature(derRepresentation:releaseSignature)
    guard policyPin != releasePin, key.publicKey.x963Representation==policyPin,
          release.isValidSignature(releaseProof,for:ticketBytes), isHex(challenge,64)
    else { throw Invalid.envelope }
    let d=try record(raw)
    let common:Set<String>=["schema","operation","owner_nonce","ticket_sha256","challenge"]
    guard d["operation"] as? String=="paper_only_fresh_epoch",
          d["owner_nonce"] as? String==ticket["owner_nonce"] as? String,
          d["ticket_sha256"] as? String==hex(SHA256.hash(data:ticketBytes)),
          d["challenge"] as? String==challenge,
          let issued=number(ticket["issued_ms"]), let expiry=number(ticket["expires_ms"])
    else { throw Invalid.envelope }
    switch d["schema"] as? String {
    case "C11_PAPER_FRESH_EPOCH_CURRENT_POLICY_V1":
        guard Set(d.keys)==common.union(["state","observed_ms","expires_ms"]),
              d["state"] as? String=="active", let at=number(d["observed_ms"]),
              let exp=number(d["expires_ms"]), issued<=at, at<=now, now<exp,
              exp<=expiry, exp-at<=5_000 else { throw Invalid.envelope }
    case "C11_PAPER_FRESH_EPOCH_CONSUMED_V1":
        let envelope=try record(packet)
        guard Set(d.keys)==common.union(["new_volume_identity","scope_digest","at_ms"]),
              let expected=envelope["expected"] as? Record, let scope=expected["scope"] as? Record,
              d["new_volume_identity"] as? String==scope["new_volume_identity"] as? String,
              d["scope_digest"] as? String==ticket["scope_digest"] as? String,
              let at=number(d["at_ms"]), issued<=at, at<=now, now-at<=5_000 else { throw Invalid.envelope }
    default: throw Invalid.envelope
    }
    return try key.signature(for:raw).derRepresentation
}

func isolatedSigningProof() throws {
    let release=P256.Signing.PrivateKey(), policy=P256.Signing.PrivateKey()
    let pin=release.publicKey.x963Representation, trust=policy.publicKey.x963Representation
    let id=String(repeating:"a",count:64), challenge=String(repeating:"b",count:64)
    let scope:Record=["mode":"FRESH_PAPER_EPOCH_V1","dry_run":true,"wallet_usdt":1000,
        "generation_floor":6,"old_snapshot_receipt_sha":id,"new_volume_identity":id,
        "native_row_zero_proof_sha":id,"publication_binding":id,"ledger_identity":[1,2],
        "lock_identity":[1,3],"archive_identity":[1,4]]
    var bindings:Record=["candidate_runtime":id,"catalog_digest":id,"ci_evidence":id,"owner_nonce":id,
        "policy_digest":id,"policy_revision":5,"rollback_image":"sha256:"+id]
    var ticket=bindings
    ticket["schema"]="C11_PAPER_FRESH_EPOCH_RELEASE_V1"
    ticket["operation"]="paper_only_fresh_epoch"
    ticket["issuer"]=hex(SHA256.hash(data:pin))
    ticket["scope_digest"]=hex(SHA256.hash(data:try encoded(scope)))
    ticket["issued_ms"]=900; ticket["expires_ms"]=2000
    bindings["scope"]=scope
    func packet(_ ticket: Record) throws -> Data {
        try encoded(["schema":"C11_FRESH_EPOCH_ENVELOPE_PREFLIGHT_V1",
             "release_pin":hex(pin),"expected":bindings,"ticket_hex":hex(try encoded(ticket))])
    }
    let raw=try packet(ticket)
    let sig=try exactFreshReleaseSignature(raw,now:1000,key:release)
    let base:Record=["operation":"paper_only_fresh_epoch","owner_nonce":id,
        "ticket_sha256":hex(SHA256.hash(data:try encoded(ticket))),"challenge":challenge]
    var witness=base
    witness["schema"]="C11_PAPER_FRESH_EPOCH_CURRENT_POLICY_V1"
    witness["state"]="active"; witness["observed_ms"]=1000; witness["expires_ms"]=1500
    var consume=base
    consume["schema"]="C11_PAPER_FRESH_EPOCH_CONSUMED_V1"
    consume["new_volume_identity"]=id; consume["scope_digest"]=ticket["scope_digest"]
    consume["at_ms"]=1000
    for row in [witness,consume] {
        let body=try encoded(row)
        let signature=try exactFreshWitnessSignature(body,packet:raw,releaseSignature:sig,
                            policyPin:trust,challenge:challenge,now:1000,key:policy)
        guard policy.publicKey.isValidSignature(
                try P256.Signing.ECDSASignature(derRepresentation:signature),for:body),
              (try? exactFreshWitnessSignature(body,packet:raw,releaseSignature:sig,
                            policyPin:pin,challenge:challenge,now:1000,key:release)) == nil,
              (try? exactFreshWitnessSignature(body,packet:raw,releaseSignature:sig,
                            policyPin:trust,challenge:id,now:1000,key:policy)) == nil
        else { throw Invalid.envelope }
    }
    ticket["operation"]="paper_only_cutover"
    guard (try? exactFreshReleaseSignature(packet(ticket),now:1000,key:release)) == nil
    else { throw Invalid.envelope }
}


do {
    if CommandLine.arguments == [CommandLine.arguments[0], "--self-test-isolated-signers"] {
        try isolatedSigningProof()
        print("C11_FRESH_EPHEMERAL_RELEASE_POLICY_CONSUME_ROLE_SEPARATION_PASS")
        exit(0)
    }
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
