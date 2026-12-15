"""Offline setup. Creates a fresh installation, never overwrites an old one."""
import os,sys,re,secrets
from pathlib import Path
from datetime import datetime,timedelta,timezone
from cryptography import x509
from cryptography.hazmat.primitives import serialization,hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID
def init(root,host):
    if len(host)>95 or not all(re.fullmatch('[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?',x) for x in host.split('.')) or host.replace('.','').isdigit():raise ValueError('Use a DNS hostname')
    root.mkdir(mode=0o700)
    def store(name,value):
        with os.fdopen(os.open(root/name,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600),'wb') as f:f.write(value)
    now=datetime.now(timezone.utc)
    ca=ec.generate_private_key(ec.SECP256R1())
    leaf=ec.generate_private_key(ec.SECP256R1())
    def name(s):return x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME,s)])
    def builder(key,cn,days,root_cert):
        return x509.CertificateBuilder().subject_name(name(cn)).issuer_name(name('Sprout private root')).public_key(key.public_key()).serial_number(x509.random_serial_number()).not_valid_before(now-timedelta(minutes=10)).not_valid_after(now+timedelta(days=days)).add_extension(x509.BasicConstraints(ca=root_cert,path_length=0 if root_cert else None),True).add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()),False).add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca.public_key()),False).add_extension(x509.KeyUsage(True,False,False,False,False,root_cert,root_cert,False,False),True)
    cert=builder(ca,'Sprout private root',1100,True).sign(ca,hashes.SHA256())
    peer=builder(leaf,host[:64],1095,False).add_extension(x509.SubjectAlternativeName([x509.DNSName(host)]),False).add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]),False).sign(ca,hashes.SHA256())
    store('host',host.encode())
    store('ca.pem',cert.public_bytes(serialization.Encoding.PEM))
    store('server.pem',peer.public_bytes(serialization.Encoding.PEM))
    store('server.key',leaf.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption()))
    store('device.hex',secrets.token_hex(32).encode())
if __name__=='__main__':
    if len(sys.argv)!=3:sys.exit('setup_keys.py NEW_PRIVATE_FOLDER DNS_HOSTNAME')
    init(Path(sys.argv[1]),sys.argv[2])
