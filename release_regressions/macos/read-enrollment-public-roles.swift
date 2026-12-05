// Read public enrollment pins from the two fixed system-keychain roles.
// Does not sign, generate, export private material, prompt, or grant approval.
import CryptoKit
import Foundation
import LocalAuthentication
import Security

enum Failure: Error { case refused }

func publicPin(_ data: Data) throws -> String {
    guard data.count == 65 && data.first == 4 else { throw Failure.refused }
    _ = try P256.Signing.PublicKey(x963Representation: data)
    return data.map { String(format: "%02x", $0) }.joined()
}

func enrollmentRoles(policy: Data, release: Data) throws -> [String:String] {
    guard policy != release else { throw Failure.refused }
    return ["policy_pin":try publicPin(policy), "release_pin":try publicPin(release)]
}

func readPublic(_ label: String, _ chain: SecKeychain) throws -> Data {
    let context = LAContext()
    context.interactionNotAllowed = true
    let query: [CFString:Any] = [
        kSecClass:kSecClassKey,kSecAttrLabel:label,kSecAttrKeyClass:kSecAttrKeyClassPrivate,
        kSecAttrKeyType:kSecAttrKeyTypeECSECPrimeRandom,kSecMatchSearchList:[chain],
        kSecReturnRef:true,kSecMatchLimit:kSecMatchLimitAll,kSecUseAuthenticationContext:context
    ]
    var result: CFTypeRef?
    guard SecItemCopyMatching(query as CFDictionary,&result) == errSecSuccess,
          let items = result as? [AnyObject], items.count == 1,
          CFGetTypeID(items[0]) == SecKeyGetTypeID(),
          let key = SecKeyCopyPublicKey(items[0] as! SecKey),
          let bytes = SecKeyCopyExternalRepresentation(key,nil) as Data?
    else { throw Failure.refused }
    return bytes
}

do {
    switch Array(CommandLine.arguments.dropFirst()) {
    case ["--self-test"]:
        let policy = P256.Signing.PrivateKey().publicKey.x963Representation
        let release = P256.Signing.PrivateKey().publicKey.x963Representation
        let roles = try enrollmentRoles(policy:policy,release:release)
        guard roles["policy_pin"] == (try publicPin(policy)),
              roles["release_pin"] == (try publicPin(release)),
              (try? enrollmentRoles(policy:policy,release:policy)) == nil,
              (try? enrollmentRoles(policy:policy,release:Data(repeating:4,count:65))) == nil
        else { throw Failure.refused }
        print("C11_ENROLLMENT_PUBLIC_ROLES_SELF_TEST_PASSED")
    case ["--read-public"]:
        var keychain: SecKeychain?
        guard SecKeychainOpen("/Library/Keychains/System.keychain",&keychain) == errSecSuccess,
              let system = keychain else { throw Failure.refused }
        let policy = try readPublic("org.pokadot.paper-release.current-policy",system)
        let release = try readPublic("org.pokadot.paper-release.independent-release",system)
        let roles = try enrollmentRoles(policy:policy,release:release)
        let encoded = try JSONSerialization.data(withJSONObject:roles,options:[.sortedKeys])
        FileHandle.standardOutput.write(encoded + Data([10]))
    default:
        throw Failure.refused
    }
} catch {
    FileHandle.standardError.write(Data("C11_ENROLLMENT_PUBLIC_ROLES_REFUSED\n".utf8))
    exit(2)
}
