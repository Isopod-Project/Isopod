"""Who built a self-update bundle (#230). See docs/adr/0004-signed-update-bundles.md.

The release workflow signs each bundle's SHA-256 with a certificate that Sigstore gives out for one
workflow run. The certificate names the repository, the workflow file and the tag it ran for. So
there's no key to keep, and files somebody swaps in a release can't pass.
"""
import json

ISSUER = "https://token.actions.githubusercontent.com"
# The workflow files whose bundles are accepted. An install only knows this list from its own version, so a
# release with a new name in it has to be out before that workflow signs anything.
WORKFLOWS = (".github/workflows/release-bundles.yml",)
PROVENANCE = "https://slsa.dev/provenance/v1"


class SignatureError(Exception):
    """The signature isn't right."""


class SignatureServiceError(Exception):
    """The signature couldn't be checked."""


def check(signature: bytes, name: str, sha256: str, repo: str, ref: str, *, offline: bool = False) -> None:
    """Raise unless one of WORKFLOWS in `repo` signed the file `name` with this SHA-256, running for `ref`.
    offline doesn't ask Sigstore for its current keys. It uses the ones from the last time, or those that came with the library."""
    # Only needed here, and it takes a moment to load
    from sigstore.errors import Error, NetworkError, TUFError, VerificationError
    from sigstore.models import Bundle, InvalidBundle
    from sigstore.verify import Verifier, policy

    try:
        verifier = Verifier.production(offline=offline)
    except (NetworkError, TUFError, OSError) as e:
        raise SignatureServiceError(str(e)) from e
    signer = policy.AllOf([
        policy.AnyOf([policy.Identity(identity=f"https://github.com/{repo}/{workflow}@{ref}", issuer=ISSUER) for workflow in WORKFLOWS]),
        policy.OIDCSourceRepositoryURI(f"https://github.com/{repo}"),
        policy.OIDCSourceRepositoryRef(ref),
        policy.OIDCRunnerEnvironment("github-hosted"),
    ])
    try:
        kind, payload = verifier.verify_dsse(Bundle.from_json(signature), signer)
        statement = json.loads(payload)
        files = [(s["name"], s["digest"]["sha256"]) for s in statement["subject"]]
    except (VerificationError, InvalidBundle, Error, ValueError, KeyError, TypeError) as e:
        raise SignatureError(str(e)) from e
    if kind != "application/vnd.in-toto+json" or statement.get("predicateType") != PROVENANCE:
        raise SignatureError(f"It's a signature for something else: {kind}, {statement.get('predicateType')}")
    if (name, sha256) not in files:
        raise SignatureError(f"It's a signature for other files: {files}")
