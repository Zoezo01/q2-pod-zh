# Q2 Pod 2.0.9 security and privacy review

[Read the report (PDF)](security/q2-pod-2.0.9.pdf) · [Markdown](security/q2-pod-2.0.9.md) · [Evidence and model replies (ZIP)](security/q2-pod-2.0.9-evidence.zip)

Fable 5.2 and Astra 6.3 reviewed the same evidence separately. Both recommend [2.0.9](https://github.com/DiamondBond/q2-pod/releases/tag/2.0.9) for everyday listening with moderate confidence.

Q2 Pod apps can read files on your microSD card, including any logins saved there. Whether you use the App Store or install apps manually, choose only apps you trust.

The public download matched GitHub’s SHA-256 and two local builds of [the tagged source](https://github.com/DiamondBond/q2-pod/tree/96429d8650e787cb0479c4eaa368234a72ac8053) byte for byte. Q2 Pod ran the checks and supplied the records. The report covers the release file, selected tests and documented behavior.

## Check your download

For **2.0.9 only**, [update.tar](https://github.com/DiamondBond/q2-pod/releases/download/2.0.9/update.tar) is **52,449,280 bytes**. Run the command for your computer in the download folder.

| System | Command |
| --- | --- |
| Windows PowerShell | `Get-FileHash .\update.tar -Algorithm SHA256` |
| macOS | `shasum -a 256 update.tar` |
| Linux | `sha256sum update.tar` |

Compare all 64 characters with the SHA-256 below, ignoring letter case. **If they differ, do not install the file.**

```text
f687c859e7e31817883c02c6dbde4f685875d48a0f391cc6a1b4cf34bf65f68d
```

GitHub hosts both the file and the [release record](https://api.github.com/repos/DiamondBond/q2-pod/releases/tags/2.0.9). A match verifies the file against that record. It cannot guarantee the firmware is safe.

[Previous review for 2.0.8](https://github.com/DiamondBond/q2-pod/blob/4cf43e9897515d2a626a7b4864033fb82d8bdb67/docs/security-review.md) · [Report a security problem privately](../SECURITY.md)
