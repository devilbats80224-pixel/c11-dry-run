// Separate release signer. Only root can sign a ticket from the protected broker folder.
// Does not generate or enroll keys and does not accept runtime paths, pins, or ticket bytes from callers.
import CoreFoundation
import CryptoKit
import Darwin
import Foundation
import LocalAuthentication
import Security

enum Refused: Error { case invalid }
let label = "org.pokadot.paper-release.independent-release"
let names = ["private", "var", "db", "paper-release", "issuance-review.json"]
let digests: Set<String> = ["policy_digest", "ledger_digest", "scope_digest", "candidate_runtime",
                            "catalog_digest", "ci_evidence", "backup_evidence"]
let images: Set<String> = ["parent_image", "rollback_image", "candidate_base_image"]
let timeFields: Set<String> = ["issued_ms", "expires_ms", "owner_policy_since_ms", "finish_checks_ms"]
let binding = digests.union(images).union(["policy_revision"])
let ticketFields = binding.union(timeFields).union(["schema", "operation", "issuer", "nonce"])
let algorithm = SecKeyAlgorithm.ecdsaSignatureMessageX962SHA256

func isHex(_ raw: String, _ length: Int) -> Bool {
    raw.utf8.count == length && raw.utf8.allSatisfy {
        (48...57).contains($0) || (97...102).contains($0)
    }
}
func hex<S: Sequence>(_ raw: S) -> String where S.Element == UInt8 {
    raw.map { String(format: "%02x", $0) }.joined()
}
func exactInt(_ value: Any?) -> Int64? {
    guard let n = value as? NSNumber, CFGetTypeID(n) != CFBooleanGetTypeID(),
          String(n.int64Value) == n.stringValue else { return nil }
    return n.int64Value
}
func canonical(_ data: Data) throws -> [String: Any] {
    guard (1...8192).contains(data.count),
          let d = try JSONSerialization.jsonObject(with: data) as? [String: Any],
          try JSONSerialization.data(withJSONObject: d, options: [.sortedKeys]) == data
    else { throw Refused.invalid }
    return d
}
func exactReview(_ raw: Data, now: Int64) throws -> (Data, String) {
    let review = try canonical(raw)
    guard Set(review.keys) == ["schema", "release_pin", "expected", "ticket_hex"],
          review["schema"] as? String == "C11_PROTECTED_INDEPENDENT_ISSUANCE_V1",
          let pin = review["release_pin"] as? String, pin.hasPrefix("04"), isHex(pin,130),
          let expected = review["expected"] as? [String: Any], Set(expected.keys) == binding,
          let str = review["ticket_hex"] as? String,
          str.utf8.count.isMultiple(of:2), isHex(str,str.utf8.count),
          let pinData = decodeHex(pin), let ticket = decodeHex(str)
    else { throw Refused.invalid }
    let d = try canonical(ticket)
    guard Set(d.keys) == ticketFields,
          d["schema"] as? String == "C11_PAPER_STANDING_RELEASE_V1",
          d["operation"] as? String == "paper_only_cutover",
          d["issuer"] as? String == hex(SHA256.hash(data: pinData)),
          let nonce = d["nonce"] as? String, isHex(nonce,64),
          let rev = exactInt(d["policy_revision"]), rev > 0, rev == exactInt(expected["policy_revision"]),
          let approved = exactInt(d["owner_policy_since_ms"]), let ready = exactInt(d["finish_checks_ms"]),
          let issued = exactInt(d["issued_ms"]), let expires = exactInt(d["expires_ms"]),
          0 <= approved, approved <= ready, ready <= issued, issued <= now,
          now < expires, expires - issued <= 900_000
    else { throw Refused.invalid }
    for k in digests.union(images) {
        guard let value = d[k] as? String, value == expected[k] as? String else { throw Refused.invalid }
        if images.contains(k) {
            guard value.hasPrefix("sha256:"), isHex(String(value.dropFirst(7)),64) else { throw Refused.invalid }
        } else if !isHex(value,64) { throw Refused.invalid }
    }
    return (ticket, pin)
}
func decodeHex(_ raw: String) -> Data? {
    let bytes = Array(raw.utf8)
    guard bytes.count % 2 == 0 else { return nil }
    var out = Data()
    for i in stride(from:0,to:bytes.count,by:2) {
        func int(_ c:UInt8)->UInt8? { (48...57).contains(c) ? c-48 : ((97...102).contains(c) ? c-87 : nil) }
        guard let hi=int(bytes[i]), let lo=int(bytes[i+1]) else { return nil }
        out.append(hi*16+lo)
    }
    return out
}
func readProtectedReview() throws -> Data {
    var fd = open("/",O_RDONLY|O_DIRECTORY|O_CLOEXEC)
    guard fd>=0 else { throw Refused.invalid }
    defer { close(fd) }
    for (idx, name) in names.enumerated() {
        let isDir = idx < names.count-1
        let fresh = openat(fd,name,O_RDONLY|O_CLOEXEC|O_NOFOLLOW|O_NONBLOCK|(isDir ? O_DIRECTORY : 0))
        guard fresh>=0 else { throw Refused.invalid }
        close(fd); fd=fresh
        var st=stat()
        guard fstat(fd,&st)==0, st.st_uid==0, st.st_mode&0o022==0,
              st.st_mode&S_IFMT==(isDir ? S_IFDIR : S_IFREG)
        else { throw Refused.invalid }
        if let acl=acl_get_fd_np(fd,ACL_TYPE_EXTENDED) {
            acl_free(UnsafeMutableRawPointer(acl))
            throw Refused.invalid
        } else if errno != ENOENT { throw Refused.invalid }
        if !isDir {
            guard st.st_nlink==1,st.st_size>0,st.st_size<=8192 else { throw Refused.invalid }
        }
    }
    let fh=FileHandle(fileDescriptor:fd,closeOnDealloc:false)
    guard let raw=try fh.read(upToCount:8193), (1...8192).contains(raw.count),
          (try fh.read(upToCount:1) ?? Data()).isEmpty else { throw Refused.invalid }
    return raw
}
func enrolledKey() throws -> SecKey {
    var chain:SecKeychain?
    guard SecKeychainOpen("/Library/Keychains/System.keychain",&chain)==errSecSuccess,
          let store=chain else { throw Refused.invalid }
    let context=LAContext()
    context.interactionNotAllowed=true
    let q:[CFString:Any]=[kSecClass:kSecClassKey,kSecAttrLabel:label,kSecAttrKeyClass:kSecAttrKeyClassPrivate,
        kSecAttrKeyType:kSecAttrKeyTypeECSECPrimeRandom,kSecMatchSearchList:[store],
        kSecReturnRef:true,kSecMatchLimit:kSecMatchLimitAll,kSecUseAuthenticationContext:context]
    var result:CFTypeRef?
    guard SecItemCopyMatching(q as CFDictionary,&result)==errSecSuccess,
          let list=result as? [AnyObject],list.count==1,CFGetTypeID(list[0])==SecKeyGetTypeID()
    else { throw Refused.invalid }
    return list[0] as! SecKey
}
func sign(_ raw:Data, pin:String, key:SecKey, persistent:Bool) throws -> Data {
    guard let attrs=SecKeyCopyAttributes(key) as? [CFString:Any],
          attrs[kSecAttrIsPermanent] as? Bool == persistent,
          attrs[kSecAttrIsExtractable] as? Bool == false,
          SecKeyCopyExternalRepresentation(key,nil)==nil,
          let pub=SecKeyCopyPublicKey(key),
          let pubData=SecKeyCopyExternalRepresentation(pub,nil) as Data?,
          hex(pubData)==pin,
          let signed=SecKeyCreateSignature(key,algorithm,raw as CFData,nil) as Data?,
          (8...72).contains(signed.count),
          (try P256.Signing.PublicKey(x963Representation:pubData))
              .isValidSignature(try P256.Signing.ECDSASignature(derRepresentation:signed),for:raw)
    else { throw Refused.invalid }
    return signed
}
do {
    // Preflight never uses an enrolled key, and emits no signed material.
    if CommandLine.arguments == [CommandLine.arguments[0],"--validate-test-envelope"] {
        guard let source=try FileHandle.standardInput.read(upToCount:8193) else { throw Refused.invalid }
        _ = try exactReview(source,now:1_000)
        print("C11_NATIVE_INDEPENDENT_RELEASE_ENVELOPE_PASS_NOT_SIGNED")
    } else {
        guard CommandLine.arguments.count==1, geteuid()==0 else { throw Refused.invalid }
        let (ticket,pin)=try exactReview(readProtectedReview(),now:Int64(Date().timeIntervalSince1970*1000))
        let signature=try sign(ticket,pin:pin,key:enrolledKey(),persistent:true)
        print(hex(signature))
    }
} catch {
    FileHandle.standardError.write(Data("C11_INDEPENDENT_RELEASE_SIGNER_REFUSED\n".utf8))
    exit(2)
}
