"""The check of who built a self-update bundle (#230), with a real signature of two made-up v9.0.0 bundles.

update-signature.json was made by .github/workflows/release-bundles.yml on a branch, not for a tag, so
Update Now would never accept it. To make a new one, let the workflow run on a branch without its upload step.
"""
import json
import os
import unittest
from unittest import mock

from backend import update_signature

with open(os.path.join(os.path.dirname(__file__), "update-signature.json"), "rb") as f:
    SIGNATURE = f.read()
REPO = "Isopod-Project/Isopod"
REF = "refs/heads/230-signing-test"
AMD64 = ("isopod-app-v9.0.0-amd64.tar.gz", "4586005c96ea98c5768a8688f2615f53cb0ed8775951f616d8f2165d2dc63e58")
ARM64 = ("isopod-app-v9.0.0-arm64.tar.gz", "e29cd574797b6ee5f869e0ea5955827ba7de497b96e704633688de5b02b9f1dc")


class SignatureTests(unittest.TestCase):
    def check(self, signature=SIGNATURE, file=AMD64, repo=REPO, ref=REF):
        update_signature.check(signature, *file, repo, ref, offline=True)

    def test_both_bundles_pass(self):
        self.check(file=AMD64)
        self.check(file=ARM64)

    def test_another_origin_is_refused(self):
        for what, wrong in (("another tag", {"ref": "refs/tags/v9.0.0"}), ("a longer branch name", {"ref": REF + "2"}), ("another repository", {"repo": "someone/Isopod"}),
                            ("a changed file", {"file": (AMD64[0], "0" * 64)}), ("the file for another machine", {"file": (AMD64[0], ARM64[1])}),
                            ("another version's name", {"file": ("isopod-app-v9.0.1-amd64.tar.gz", AMD64[1])})):
            with self.subTest(what), self.assertRaises(update_signature.SignatureError):
                self.check(**wrong)

    def test_another_workflow_is_refused(self):
        with mock.patch.object(update_signature, "WORKFLOWS", (".github/workflows/e2e.yml",)), self.assertRaises(update_signature.SignatureError):
            self.check()

    def test_a_new_workflow_name_can_be_added_next_to_the_old_one(self):
        with mock.patch.object(update_signature, "WORKFLOWS", (".github/workflows/new.yml", *update_signature.WORKFLOWS)):
            self.check()

    def test_a_changed_or_broken_signature_is_refused(self):
        def changed(edit) -> bytes:
            data = json.loads(SIGNATURE)
            edit(data)
            return json.dumps(data).encode()

        def other_payload(data):
            import base64
            text = base64.b64decode(data["dsseEnvelope"]["payload"]).replace(AMD64[1].encode(), b"0" * 64)
            data["dsseEnvelope"]["payload"] = base64.b64encode(text).decode()
        self.check(changed(lambda data: None))
        for what, signature in (("another payload", changed(other_payload)), ("no log entry", changed(lambda d: d["verificationMaterial"].update(tlogEntries=[]))),
                                ("no signature", changed(lambda d: d["dsseEnvelope"].update(signatures=[]))),
                                ("empty", b""), ("not JSON", b"\xff\x00"), ("empty JSON", b"{}"), ("a web page", b"<html></html>")):
            with self.subTest(what), self.assertRaises(update_signature.SignatureError):
                self.check(signature)

    def test_a_valid_signature_for_something_else_is_refused(self):
        statement = {"predicateType": update_signature.PROVENANCE, "subject": [{"name": AMD64[0], "digest": {"sha256": AMD64[1]}}]}
        kind = "application/vnd.in-toto+json"
        for what, answer, accepted in (("provenance", (kind, statement), True), ("another payload", ("text/plain", statement), False),
                                       ("another statement", (kind, {**statement, "predicateType": "https://spdx.dev/Document"}), False),
                                       ("no files", (kind, {**statement, "subject": []}), False), ("no list", (kind, ["x"]), False)):
            with self.subTest(what), mock.patch("sigstore.verify.Verifier.verify_dsse", return_value=(answer[0], json.dumps(answer[1]).encode())):
                if accepted:
                    self.check()
                else:
                    with self.assertRaises(update_signature.SignatureError):
                        self.check()

    def test_says_when_sigstore_cannot_be_reached(self):
        from sigstore.errors import TUFError
        with mock.patch("sigstore.verify.Verifier.production", side_effect=TUFError("down")), self.assertRaises(update_signature.SignatureServiceError):
            self.check()


if __name__ == "__main__":
    unittest.main()
