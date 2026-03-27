# =============================================================================
# security/gen_certs_python.py
# Place this file at:  multiplayer-game-engine/security/gen_certs_python.py
#
# Pure-Python certificate generator using the cryptography library.
# Use this if openssl binary is not available.
#
# Install dependency:
#   pip install cryptography
#
# Run:
#   python security/gen_certs_python.py
# =============================================================================

import os
import sys
import datetime

def generate_self_signed_cert(
    cert_path: str = 'security/server.crt',
    key_path:  str = 'security/server.key'
):
    try:
        from cryptography import x509
        from cryptography.x509.oid import NameOID
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import rsa
    except ImportError:
        print("The 'cryptography' package is not installed.")
        print("Install it with:  pip install cryptography")
        sys.exit(1)

    print("Generating RSA 2048-bit private key...")
    key = rsa.generate_private_key(
        public_exponent=65537,
        key_size=2048
    )

    print("Building self-signed certificate...")
    subject = issuer = x509.Name([
        x509.NameAttribute(NameOID.COUNTRY_NAME,             "IN"),
        x509.NameAttribute(NameOID.STATE_OR_PROVINCE_NAME,   "Karnataka"),
        x509.NameAttribute(NameOID.LOCALITY_NAME,            "Bengaluru"),
        x509.NameAttribute(NameOID.ORGANIZATION_NAME,        "UniProject"),
        x509.NameAttribute(NameOID.COMMON_NAME,              "GameServer"),
    ])

    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(datetime.datetime.utcnow())
        .not_valid_after(datetime.datetime.utcnow() + datetime.timedelta(days=365))
        .add_extension(
            x509.SubjectAlternativeName([
                x509.DNSName("localhost"),
                x509.IPAddress(__import__('ipaddress').IPv4Address('127.0.0.1')),
            ]),
            critical=False
        )
        .sign(key, hashes.SHA256())
    )

    # Save private key
    os.makedirs(os.path.dirname(key_path) or '.', exist_ok=True)
    with open(key_path, 'wb') as f:
        f.write(key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.TraditionalOpenSSL,
            encryption_algorithm=serialization.NoEncryption()
        ))
    print(f"✓ Private key saved: {key_path}")

    # Save certificate
    with open(cert_path, 'wb') as f:
        f.write(cert.public_bytes(serialization.Encoding.PEM))
    print(f"✓ Certificate saved: {cert_path}")

    print()
    print(f"  Valid until: "
          f"{datetime.datetime.utcnow() + datetime.timedelta(days=365):%Y-%m-%d}")
    print("  Copy server.crt to all client machines.")


if __name__ == '__main__':
    # Run from project root
    base = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    generate_self_signed_cert(
        cert_path=os.path.join(base, 'security', 'server.crt'),
        key_path= os.path.join(base, 'security', 'server.key')
    )
