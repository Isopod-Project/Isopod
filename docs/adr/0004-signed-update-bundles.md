# Sign update bundles with the release workflow's identity

**Update Now** runs what it downloads with full control over the servers and, on host Docker, the machine. The checksum next to a bundle only shows that the download is complete: whoever can change the release's files can change the checksum too.

So `.github/workflows/release-bundles.yml` signs the bundles with [GitHub's build attestations](https://docs.github.com/en/actions/concepts/security/artifact-attestations), and `backend/update_signature.py` checks the signature before anything is unpacked or run.

## What is checked

Sigstore gives the workflow run a certificate that's valid for a few minutes and names the run's origin, and records the signature in a public log. `isopod-app-<tag>.sigstore.json` in the release holds the certificate, the signature and the log entry. **Update Now** requires that:

- the certificate and the log entry are Sigstore's, and the signature fits,
- the signer is `release-bundles.yml` of `Isopod-Project/Isopod`, running on GitHub's own runners for exactly the release's tag,
- the signed list has this file name, with its version and architecture, and the SHA-256 of the download.

There's no way to skip the check, and no setting for it. A missing, wrong or uncheckable signature leaves the install as it was, and the message says which of these it is.

## What this protects against

| Somebody can | Before | Now |
| --- | --- | --- |
| Damage or swap the download on its way | refused | refused |
| Change files of a release, for example with a leaked token that can write releases | installed | refused |
| Offer an old, signed bundle as a new version | installed | refused, because the tag is signed |
| Run changed code in the release workflow or push a tag with changed code | installed | installed, but the public log shows it |

The last row is what's left to trust: the people and tokens that can push to this repository, GitHub, and Sigstore. Building and signing are separate jobs, so npm and Python packages that run while building can't sign other files, although a bad one could still change the bundle it's in.

The check covers the download. After that the update is in `.isopod-app` in the servers folder, and it's started from there without another check. Whoever can write there already controls the install: the admin of the dashboard, and accounts on the machine with access to that folder. Server containers only get their own folder.

## Alternatives

A key of our own (minisign or similar) needs no online service. But somebody has to keep it safe and hand it over, it would sit in the repository's secrets, where the same people reach it, and nothing would show its misuse.

## Older versions

- Isopod up to v0.5.0 only knows the checksum and ignores the extra file. The first signed release also has a higher `docker/image-rev` than v0.5.0, so those installs need the manual commands for it anyway.
- Isopod with this check only installs newer releases, and all of those are signed. Releases without a signature can't be installed with **Update Now**.
- The manual commands (`git pull` and rebuild) don't use bundles. They trust the repository.

## When something changes

- **Sigstore's keys** change by themselves. The library asks for the current ones at each update.
- **The workflow file or the repository gets another name.** Installs only accept the names in `WORKFLOWS` and `GITHUB_REPO` of their own version. First publish a release, signed under the old name, that accepts both. Rename after it's out. Installs older than that release need the manual commands once.
- **A bundle must not be installed any more.** Delete its files from the release, or publish a newer release. Installs that already have it need the newer one. This withdraws the bundle but doesn't revoke its signature: whoever can put the same files back into that release can offer it again to installs older than it.
- **Signing fails during a release.** The release has no bundles, and the dashboard shows the manual commands. Run the workflow again: **Actions → Release Bundles → Run workflow**, and choose the release's tag instead of a branch. That's safe to repeat. The files are replaced one after the other, so for a moment they can be from two runs. **Update Now** then refuses them, and works again when the run is done.
