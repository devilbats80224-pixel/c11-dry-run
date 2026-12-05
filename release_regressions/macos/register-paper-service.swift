import Darwin
import Foundation
import Security
import ServiceManagement

private let label = "org.pokadot.paper-release"
private let installedApp = "/Library/Application Support/Pokadot/PaperRelease.app"
private let authorizedTeamFile = "/private/var/db/paper-release/publisher-team"

private func stop(_ reason: String) -> Never {
    FileHandle.standardError.write(Data((reason + "\n").utf8))
    exit(2)
}

private func protectedMetadata(_ path: String, mode: mode_t) -> Bool {
    var value = stat()
    return lstat(path, &value) == 0 && value.st_uid == 0
        && value.st_mode & S_IFMT == mode && value.st_mode & 0o022 == 0
        && (mode != S_IFREG || value.st_nlink == 1)
}

private func requireTrustedInstalledApp() {
    let refused = "C11_MAC_PAPER_REGISTRATION_UNTRUSTED_PACKAGE"
    guard Bundle.main.bundleURL.path == installedApp,
          Bundle.main.bundleIdentifier == label,
          protectedMetadata("/Library", mode: S_IFDIR),
          protectedMetadata("/Library/Application Support", mode: S_IFDIR),
          protectedMetadata("/Library/Application Support/Pokadot", mode: S_IFDIR),
          protectedMetadata(installedApp, mode: S_IFDIR),
          protectedMetadata("/private", mode: S_IFDIR),
          protectedMetadata("/private/var", mode: S_IFDIR),
          protectedMetadata("/private/var/db", mode: S_IFDIR),
          protectedMetadata("/private/var/db/paper-release", mode: S_IFDIR),
          protectedMetadata(authorizedTeamFile, mode: S_IFREG) else { stop(refused) }
    // Trust must come from pre-existing independent enrollment, not from the
    // app, a command-line pin, or an Actions artifact.
    let fd = open(authorizedTeamFile, O_RDONLY | O_NOFOLLOW | O_CLOEXEC | O_NONBLOCK)
    guard fd >= 0 else { stop(refused) }
    defer { close(fd) }
    var info = stat()
    guard fstat(fd, &info) == 0, info.st_uid == 0, info.st_nlink == 1,
          info.st_mode & S_IFMT == S_IFREG, info.st_mode & 0o022 == 0,
          info.st_size == 11 else { stop(refused) }
    var bytes = [UInt8](repeating: 0, count: 12)
    guard read(fd, &bytes, bytes.count) == 11, bytes[10] == 10,
          bytes.prefix(10).allSatisfy({ (48...57).contains($0) || (65...90).contains($0) }),
          let team = String(bytes: bytes.prefix(10), encoding: .ascii) else { stop(refused) }
    let policy = """
    identifier "\(label)" and anchor apple generic and certificate 1[field.1.2.840.113635.100.6.2.6] exists and certificate leaf[subject.OU] = "\(team)" and certificate leaf[field.1.2.840.113635.100.6.1.13] exists
    """
    var rule: SecRequirement?
    var code: SecStaticCode?
    let checks = SecCSFlags(rawValue: UInt32(kSecCSStrictValidate | kSecCSCheckAllArchitectures | kSecCSCheckNestedCode))
    guard SecRequirementCreateWithString(policy as CFString, [], &rule) == errSecSuccess,
          let rule,
          SecStaticCodeCreateWithPath(Bundle.main.bundleURL as CFURL, [], &code) == errSecSuccess,
          let code, SecStaticCodeCheckValidity(code, checks, rule) == errSecSuccess
    else { stop(refused) }
}

@available(macOS 13.0, *)
private func receipt(_ status: SMAppService.Status) -> String {
    switch status {
    case .enabled: return "C11_MAC_PAPER_SERVICE_ENABLED_NOT_DRY_RUN"
    case .requiresApproval: return "C11_MAC_PAPER_SERVICE_REQUIRES_SYSTEM_APPROVAL"
    case .notRegistered: return "C11_MAC_PAPER_SERVICE_NOT_REGISTERED"
    case .notFound: return "C11_MAC_PAPER_SERVICE_MISSING"
    @unknown default: return "C11_MAC_PAPER_SERVICE_UNKNOWN"
    }
}

@main struct RegisterPaperService {
    static func main() {
        let args = Array(CommandLine.arguments.dropFirst())
        guard args == ["--status"] || args == ["--register"] else {
            stop("C11_MAC_PAPER_REGISTRATION_INVALID_OPERATION")
        }
        guard #available(macOS 13.0, *) else {
            stop("C11_MAC_PAPER_REGISTRATION_MACOS_UNSUPPORTED")
        }
        requireTrustedInstalledApp()
        let service = SMAppService.daemon(plistName: label + ".plist")
        if args == ["--status"] || service.status == .enabled || service.status == .requiresApproval {
            print(receipt(service.status))
            return
        }
        // Only this explicit, one-time operator action can call register.
        // The OS, not this tool, handles approval; we do not set or bypass it.
        guard service.status == .notRegistered || service.status == .notFound else {
            stop("C11_MAC_PAPER_REGISTRATION_UNKNOWN_STATE")
        }
        do {
            try service.register()
        } catch {
            if service.status == .requiresApproval {
                print(receipt(service.status))
                return
            }
            stop("C11_MAC_PAPER_REGISTRATION_SYSTEM_REFUSED")
        }
        print(receipt(service.status))
    }
}
