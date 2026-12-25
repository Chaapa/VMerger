# Checking a VMerger download

The public download is the **5.5.1 RC3 source archive** for tag `v5.5.1-rc.3`. It includes the source code, tests, documentation and example film. The [first-run guide](first-run.md) lists the build requirements. A separately built portable Windows test archive includes a Python runtime and native tools.

## Earlier Windows Defender alert

On 25 December 2026, Microsoft Defender quarantined two downloads of the GitHub-generated ZIP for [an earlier revision](https://github.com/Chaapa/VMerger/commit/241f0208ae7f82667b9375a9021e04326e5dcdda) as `Trojan:Script/Wacatac.H!ml`. The events identified the archive without naming a file inside. A scan of the earlier installation found no threats. The reason for the archive alert remains unresolved.

**If your security software flags a file, stop.** Leave it in quarantine, keep protection enabled and record the download URL, revision, detection name and security intelligence version. Avoid sharing keys, logs containing personal data or your workspace.

## Verify the source

On Windows, use PowerShell in your download folder to display the SHA-256 digest.

```powershell
Get-FileHash -Algorithm SHA256 -LiteralPath '.\VMerger-5.5.1-rc.3.zip'
```

Compare it with the [dated verification record](https://github.com/Chaapa/VMerger/blob/main/docs/verification/5.5.1-rc.3.md) for that exact file. If the digest differs, stop and investigate. [GitHub can regenerate source archives](https://docs.github.com/en/repositories/working-with-files/using-files/downloading-source-code-archives#stability-of-source-code-archives). A matching checksum identifies a particular download. It cannot establish that the code is safe.

Maintainers with an independent, trusted Git checkout can compare every ZIP member to the tag without extracting or running the download. Run this command from the trusted checkout with the downloaded archive in its parent directory.

```sh
python -I -S scripts/verify_source.py ../VMerger-5.5.1-rc.3.zip v5.5.1-rc.3
```

Windows setup requires SHA-256 hashes for Python 3.12 x64 wheels and checks the downloaded native tool archives against pinned hashes. The editor uses a frozen pnpm lockfile with dependency installation scripts disabled. The optional AI download has its own file checks.
