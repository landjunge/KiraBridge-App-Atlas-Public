"""The two values that identify the shared adapter code.

Format 1 receipts record the digest over the library files Atlas uses (jxa.fingerprint).
Format 2 receipts record the library's own execution fingerprint, which KiraBridge compares.
Both describe the same installed library.
"""

from . import jxa, schema


def execution(bundle):
    from kirabridge_app_adapters.fingerprint import execution_fingerprint

    return execution_fingerprint(jxa.adapter(str(bundle)))["fingerprint"]


def of_card(card, bundle):
    return execution(bundle) if card["format"] == schema.FORMAT_2 else jxa.fingerprint()

