#!/bin/bash
# =============================================================================
# security/gen_certs.sh
# Place this file at:  multiplayer-game-engine/security/gen_certs.sh
#
# Generates a self-signed SSL/TLS certificate for development/demo use.
#
# WHY WE NEED THIS:
#   Our server uses SSL/TLS to encrypt the JOIN handshake.
#   SSL requires a certificate (proves server identity) and a private key.
#   In production you'd get a certificate from Let's Encrypt or a CA.
#   For our demo, we generate a self-signed certificate.
#
# WHAT THIS CREATES:
#   server.key  — Private key (keep secret! never commit to git)
#   server.crt  — Certificate (public, shared with clients for verification)
#
# Run:
#   cd security
#   bash gen_certs.sh
# =============================================================================

echo "Generating self-signed SSL certificate..."
echo ""

# Change to script directory
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

# Generate private key + self-signed certificate
# -x509          : output a self-signed certificate (not a CSR)
# -newkey rsa:2048: generate a new RSA 2048-bit key pair
# -keyout        : save the private key here
# -out           : save the certificate here
# -days 365      : certificate valid for 1 year
# -nodes         : do NOT encrypt the private key (no passphrase = easier for demo)
# -subj          : certificate subject (CN = server hostname or IP)
openssl req -x509 \
    -newkey rsa:2048 \
    -keyout server.key \
    -out server.crt \
    -days 365 \
    -nodes \
    -subj "/CN=GameServer/O=UniProject/C=IN/ST=Karnataka/L=Bengaluru"

if [ $? -eq 0 ]; then
    echo ""
    echo "✓ Certificate generated successfully!"
    echo "  server.key  — private key (keep this secret)"
    echo "  server.crt  — certificate (copy to clients for verification)"
    echo ""
    echo "Certificate details:"
    openssl x509 -in server.crt -noout -subject -dates
else
    echo "✗ openssl not found or failed."
    echo "  Install openssl:"
    echo "    Ubuntu/Debian: sudo apt install openssl"
    echo "    Mac:           brew install openssl"
    echo "    Windows:       install from https://slproweb.com/products/Win32OpenSSL.html"
    exit 1
fi
