import unittest

from core.services import user_identity_service as identity


class UserIdentityServiceTest(unittest.TestCase):
    def test_keypair_sign_verify(self):
        private, public = identity.generate_user_keypair()
        self.assertEqual(identity.public_key_from_private(private), public)
        payload = {"type": "message", "from": "sases_a", "to": "sases_b", "n": 1}
        signature = identity.sign_payload(private, payload)
        self.assertTrue(identity.verify_payload(public, payload, signature))
        self.assertFalse(identity.verify_payload(public, {"type": "message", "from": "sases_x"}, signature))

    def test_canonical_payload_is_order_independent(self):
        a = {"b": 2, "a": 1}
        b = {"a": 1, "b": 2}
        self.assertEqual(identity.canonical_payload(a), identity.canonical_payload(b))

    def test_signature_is_bound_to_payload(self):
        private, public = identity.generate_user_keypair()
        signature = identity.sign_payload(private, "hello")
        self.assertTrue(identity.verify_payload(public, "hello", signature))
        self.assertFalse(identity.verify_payload(public, "hello!", signature))

    def test_invalid_public_key_rejected(self):
        with self.assertRaises(ValueError):
            identity.register_device(1, "not-a-key")

    def test_fingerprint_stable(self):
        _, public = identity.generate_user_keypair()
        self.assertEqual(identity.fingerprint(public), identity.fingerprint(public))
        self.assertEqual(len(identity.fingerprint(public)), 16)

    def test_challenge_payload(self):
        private, public = identity.generate_user_keypair()
        challenge = "one-time"
        message = identity.challenge_payload(challenge)
        signature = identity.sign_payload(private, message)
        self.assertTrue(identity.verify_payload(public, message, signature))
        self.assertFalse(identity.verify_payload(public, "other", signature))


if __name__ == "__main__":
    unittest.main()
