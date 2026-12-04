// Signs only a fresh paper-policy witness, using an already enrolled system key.
// No key creation in service mode, export of private material, or service registration.
import CoreFoundation
import CryptoKit
import Darwin
import Foundation
import LocalAuthentication
import Security

enum Refusal: Error { case denied }
let label = "org.pokadot.paper-release.current-policy"
let algorithm = SecKeyAlgorithm.ecdsaSignatureMessageX962SHA256

func decimal(_ value: Any?) -> Int64? {
    guard let n = value as? NSNumber, CFGetTypeID(n) != CFBooleanGetTypeID(),
          String(n.int64Value) == n.stringValue else { return nil }
    return n.int64Value
}

func hex(_ b: Data) -> String { b.map { String(format: "%02x", $0) }.joined() }

func valid(_ raw: Data, now: Int64) -> Bool {
    let fields = Set(["schema", "state", "policy_revision", "policy_digest", "receipt_sha256",
                      "challenge", "observed_ms", "expires_ms"])
    guard (1...4096).contains(raw.count), raw.last == 10,
          let d = (try? JSONSerialization.jsonObject(with: raw)) as? [String: Any],
          Set(d.keys) == fields, d["schema"] as? String == "C11_PAPER_CURRENT_POLICY_V1",
          d["state"] as? String == "active", let rev = decimal(d["policy_revision"]), rev > 0,
          let a = decimal(d["observed_ms"]), let b = decimal(d["expires_ms"]),
          0 <= a, a <= now, now < b, b - a <= 30_000,
          let encoded = try? JSONSerialization.data(withJSONObject: d, options: [.sortedKeys]),
          encoded + Data([10]) == raw else { return false }
    return ["policy_digest","receipt_sha256","challenge"].allSatisfy { name in
        guard let s = d[name] as? String, s.utf8.count == 64 else { return false }
        return s.utf8.allSatisfy { (48...57).contains($0) || (97...102).contains($0) }
    }
}

func sign(_ statement: Data, pin: String, using key: SecKey) throws -> Data {
    guard let pub = SecKeyCopyPublicKey(key),
          let bytes = SecKeyCopyExternalRepresentation(pub, nil) as Data?,
          bytes.count == 65, bytes.first == 4, hex(bytes) == pin,
          SecKeyIsAlgorithmSupported(key, .sign, algorithm),
          let result = SecKeyCreateSignature(key, algorithm, statement as CFData, nil) as Data?,
          (8...72).contains(result.count) else { throw Refusal.denied }
    return result
}

func enrolledKey() throws -> SecKey {
    // Restrict lookup to the system keychain. Never fall back to the login keychain.
    var keychain: SecKeychain?
    guard SecKeychainOpen("/Library/Keychains/System.keychain", &keychain) == errSecSuccess,
          let system = keychain else { throw Refusal.denied }
    let context = LAContext()
    context.interactionNotAllowed = true
    let query: [CFString: Any] = [
        kSecClass: kSecClassKey, kSecAttrLabel: label, kSecAttrKeyClass: kSecAttrKeyClassPrivate,
        kSecAttrKeyType: kSecAttrKeyTypeECSECPrimeRandom,
        kSecMatchSearchList: [system], kSecReturnRef: true, kSecMatchLimit: kSecMatchLimitAll,
        kSecUseAuthenticationContext: context
    ]
    var found: CFTypeRef?
    guard SecItemCopyMatching(query as CFDictionary, &found) == errSecSuccess,
          let list = found as? [AnyObject], list.count == 1,
          CFGetTypeID(list[0]) == SecKeyGetTypeID() else { throw Refusal.denied }
    return list[0] as! SecKey
}

func readWitness() throws -> Data {
    var raw = Data()
    while raw.count <= 4096 {
        guard let b = try FileHandle.standardInput.read(upToCount: 4097 - raw.count),
              !b.isEmpty else { break }
        raw.append(b)
    }
    return raw
}

func selfTest() throws {
    let bindings = ["schema":"C11_PAPER_CURRENT_POLICY_V1", "state":"active",
                    "policy_revision":5, "observed_ms":100, "expires_ms":200,
                    "policy_digest":String(repeating:"a",count:64),
                    "receipt_sha256":String(repeating:"b",count:64),
                    "challenge":String(repeating:"c",count:64)] as [String:Any]
    let data = try JSONSerialization.data(withJSONObject: bindings, options: [.sortedKeys]) + Data([10])
    guard valid(data,now:110), !valid(data,now:200), !valid(data.dropLast(),now:110),
          let key = SecKeyCreateRandomKey([kSecAttrKeyType:kSecAttrKeyTypeECSECPrimeRandom,
              kSecAttrKeySizeInBits:256,kSecAttrIsPermanent:false] as CFDictionary,nil),
          let pub = SecKeyCopyPublicKey(key),
          let pubData = SecKeyCopyExternalRepresentation(pub,nil) as Data? else { throw Refusal.denied }
    let signed = try sign(data,pin:hex(pubData),using:key)
    let crypto = try P256.Signing.PublicKey(x963Representation: pubData)
    guard crypto.isValidSignature(try P256.Signing.ECDSASignature(derRepresentation: signed),for:data),
          (try? sign(data,pin:String(repeating:"0",count:130),using:key)) == nil else { throw Refusal.denied }
}

do {
    let args = Array(CommandLine.arguments.dropFirst())
    if args == ["--self-test"] {
        try selfTest()
        print("C11_MAC_POLICY_NATIVE_SIGNER_EPHEMERAL_SELF_TEST")
    } else {
        guard geteuid() == 0, args.count == 1, args[0].utf8.count == 130,
              args[0].hasPrefix("04"), args[0].utf8.allSatisfy({
                  (48...57).contains($0) || (97...102).contains($0) }) else { throw Refusal.denied }
        let raw = try readWitness()
        guard valid(raw,now:Int64(Date().timeIntervalSince1970*1000)) else { throw Refusal.denied }
        let result = try sign(raw,pin:args[0],using:enrolledKey())
        print(hex(result))
    }
} catch {
    FileHandle.standardError.write(Data("C11_MAC_POLICY_SIGNER_REFUSED\n".utf8))
    exit(2)
}
