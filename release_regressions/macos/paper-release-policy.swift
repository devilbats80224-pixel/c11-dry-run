// Entry in the staged application. No enrollment or credentials are embedded.
import CryptoKit
import Darwin
import Foundation

func fail() -> Never {
    FileHandle.standardError.write(Data("C11_MAC_PACKAGED_BOOT_REFUSED\n".utf8))
    exit(2)
}

@main struct PolicyEntry {
    static func main() {
        let args = Array(CommandLine.arguments.dropFirst())
        let inspection = args == ["--inspect"]
        let administrativeRegistration = args == ["--register-detached"] && geteuid() == 0
        guard inspection || args == ["--probe-connection"] || administrativeRegistration || (args.isEmpty && geteuid() == 0),
              let executable = Bundle.main.executableURL else { fail() }
        let app = executable.deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
        let payload = app.appendingPathComponent("Contents/Resources/paper-policy.pyz")
        if !inspection {
            guard app.path == "/Library/Application Support/Pokadot/PaperRelease.app" else { fail() }
            var check = payload
            while check.path != "/" {
                var info = stat()
                guard lstat(check.path, &info) == 0, info.st_uid == 0, info.st_mode & 0o022 == 0 else { fail() }
                let expected = check == payload ? S_IFREG : S_IFDIR
                guard info.st_mode & S_IFMT == expected else { fail() }
                check.deleteLastPathComponent()
            }
        }
        guard let bytes = try? Data(contentsOf: payload),
              bytes.count <= 262144,
              SHA256.hash(data: bytes).map({ String(format: "%02x", $0) }).joined() == embeddedPayloadDigest else { fail() }
        let python = "/usr/bin/python3"
        let arguments = [python, "-I", "-S", "-B", payload.path] + args
        var argv: [UnsafeMutablePointer<CChar>?] = arguments.map { strdup($0) }
        argv.append(nil)
        var env: [UnsafeMutablePointer<CChar>?] = [strdup("PATH=/usr/bin:/bin"), nil]
        execve(python, &argv, &env)
        fail()
    }
}
