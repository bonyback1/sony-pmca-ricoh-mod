#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Android APK Signer compatible with Android 4.1.2 (Apache Harmony / Dalvik).
Uses OpenSSL pkcs7/smime -noattr -binary to avoid modern CMS Protect attributes
that cause INSTALL_PARSE_FAILED_NO_CERTIFICATES on legacy Android camera runtimes.
"""

import os
import sys
import shutil
import zipfile
import hashlib
import base64
import subprocess
import tempfile
import argparse

def find_openssl():
    path = shutil.which('openssl')
    if path:
        return path
    for candidate in ['/opt/homebrew/bin/openssl', '/usr/local/bin/openssl', '/usr/bin/openssl']:
        if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
    return 'openssl'

def wrap_manifest_line(line: str) -> bytes:
    """Wrap a JAR manifest header line to <= 72 UTF-8 bytes with CRLF and single-space continuation."""
    encoded = line.encode('utf-8')
    if len(encoded) <= 72:
        return encoded + b"\r\n"

    chunks = []
    cur = bytearray()
    max_bytes = 72
    for ch in line:
        ch_bytes = ch.encode('utf-8')
        if len(cur) + len(ch_bytes) > max_bytes:
            chunks.append(bytes(cur))
            cur = bytearray(b" ")
            cur.extend(ch_bytes)
        else:
            cur.extend(ch_bytes)
    if cur:
        chunks.append(bytes(cur))
    return b"\r\n".join(chunks) + b"\r\n"

def ensure_pem(pem_path=None):
    if pem_path and os.path.exists(pem_path):
        return pem_path, False
    
    # Check default project debug.pem
    script_dir = os.path.dirname(os.path.abspath(__file__))
    project_root = os.path.dirname(script_dir)
    default_pem = os.path.join(script_dir, 'debug.pem')
    if os.path.exists(default_pem):
        return default_pem, False

    default_ks = os.path.join(project_root, 'debug.keystore')
    openssl_bin = find_openssl()
    if os.path.exists(default_ks):
        try:
            cmd = [
                openssl_bin, 'pkcs12', '-in', default_ks,
                '-out', default_pem, '-nodes', '-passin', 'pass:android'
            ]
            res = subprocess.run(cmd, capture_output=True, text=True)
            if res.returncode == 0 and os.path.exists(default_pem):
                return default_pem, False
        except Exception:
            pass

    # Persist generated key at default_pem so future builds keep upgrade-compatible signatures
    cmd = [
        openssl_bin, 'req', '-x509', '-newkey', 'rsa:2048', '-sha1',
        '-keyout', default_pem,
        '-out', default_pem,
        '-days', '10000',
        '-nodes',
        '-subj', '/CN=SonyPMCADebug/O=Community/C=US'
    ]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        raise RuntimeError(f"Failed to generate debug certificate via OpenSSL: {res.stderr}")
    return default_pem, False

def sign_apk(input_apk_path, output_apk_path, pem_path=None):
    if not os.path.exists(input_apk_path):
        raise FileNotFoundError(f"Input APK not found: {input_apk_path}")
        
    actual_pem, is_temp_pem = ensure_pem(pem_path)
    openssl_bin = find_openssl()
    
    print(f"Signing {input_apk_path} -> {output_apk_path}")
    print(f"Using certificate: {'[Auto-generated Debug PEM]' if is_temp_pem else actual_pem}")
    
    try:
        # 1. Read input APK entries (excluding META-INF and directory entries)
        entries = {}
        with zipfile.ZipFile(input_apk_path, 'r') as zin:
            for item in zin.infolist():
                if item.filename.startswith('META-INF/') or item.is_dir() or item.filename.endswith('/'):
                    continue
                entries[item.filename] = (item, zin.read(item.filename))
                
        # 2. Build MANIFEST.MF (lines wrapped <= 72 UTF-8 bytes per JAR specification)
        manifest_lines = [
            wrap_manifest_line("Manifest-Version: 1.0"),
            wrap_manifest_line("Created-By: 1.0 (Android Signer)"),
            b"\r\n"
        ]
        
        manifest_sections = {}
        
        for name in sorted(entries.keys()):
            _, data = entries[name]
            sha1 = base64.b64encode(hashlib.sha1(data).digest()).decode('ascii')
            section = wrap_manifest_line(f"Name: {name}") + wrap_manifest_line(f"SHA1-Digest: {sha1}") + b"\r\n"
            manifest_sections[name] = section
            manifest_lines.append(section)
            
        manifest_bytes = b"".join(manifest_lines)
        
        # 3. Build CERT.SF (lines wrapped <= 72 UTF-8 bytes per JAR specification)
        manifest_sha1 = base64.b64encode(hashlib.sha1(manifest_bytes).digest()).decode('ascii')
        sf_lines = [
            wrap_manifest_line("Signature-Version: 1.0"),
            wrap_manifest_line("Created-By: 1.0 (Android Signer)"),
            wrap_manifest_line(f"SHA1-Digest-Manifest: {manifest_sha1}"),
            b"\r\n"
        ]
        
        for name in sorted(entries.keys()):
            sec_bytes = manifest_sections[name]
            sec_sha1 = base64.b64encode(hashlib.sha1(sec_bytes).digest()).decode('ascii')
            sf_section = wrap_manifest_line(f"Name: {name}") + wrap_manifest_line(f"SHA1-Digest: {sec_sha1}") + b"\r\n"
            sf_lines.append(sf_section)
            
        sf_bytes = b"".join(sf_lines)
        
        # 4. Sign CERT.SF using openssl smime -sign -noattr -binary
        with tempfile.NamedTemporaryFile('wb', delete=False) as sf_tmp:
            sf_tmp.write(sf_bytes)
            sf_tmp_path = sf_tmp.name
            
        rsa_tmp_path = sf_tmp_path + ".rsa"
        try:
            cmd = [
                openssl_bin, "smime", "-sign",
                "-in", sf_tmp_path,
                "-outform", "DER",
                "-inkey", actual_pem,
                "-signer", actual_pem,
                "-md", "sha1",
                "-noattr",
                "-binary",
                "-out", rsa_tmp_path
            ]
            res = subprocess.run(cmd, capture_output=True, text=True)
            if res.returncode != 0:
                raise RuntimeError(f"OpenSSL signature failed: {res.stderr}")
                
            with open(rsa_tmp_path, 'rb') as f:
                rsa_bytes = f.read()
        finally:
            if os.path.exists(sf_tmp_path):
                os.remove(sf_tmp_path)
            if os.path.exists(rsa_tmp_path):
                os.remove(rsa_tmp_path)
            
        # 5. Write output APK with 4-byte zipalign
        os.makedirs(os.path.dirname(os.path.abspath(output_apk_path)), exist_ok=True)
        with open(output_apk_path, 'wb') as f_out:
            with zipfile.ZipFile(f_out, 'w', compression=zipfile.ZIP_DEFLATED) as zout:
                # Write META-INF entries
                zout.writestr('META-INF/MANIFEST.MF', manifest_bytes)
                zout.writestr('META-INF/CERT.SF', sf_bytes)
                zout.writestr('META-INF/CERT.RSA', rsa_bytes)
                
                # Write APK contents with 4-byte alignment on uncompressed stored files
                for name in sorted(entries.keys()):
                    item, data = entries[name]
                    new_info = zipfile.ZipInfo(item.filename, item.date_time)
                    new_info.compress_type = item.compress_type
                    new_info.comment = item.comment
                    new_info.external_attr = item.external_attr
                    orig_extra = item.extra or b''
                    
                    if item.compress_type == 0:
                        fn_bytes = new_info.filename.encode('utf-8')
                        cur_offset = zout.fp.tell()
                        data_offset = cur_offset + 30 + len(fn_bytes) + len(orig_extra)
                        pad = (4 - (data_offset % 4)) % 4
                        new_info.extra = orig_extra + (b'\x00' * pad)
                    else:
                        new_info.extra = orig_extra
                        
                    zout.writestr(new_info, data)
                
        print(f"Successfully signed and 4-byte aligned APK -> {output_apk_path}")
        print(f"Files signed: {len(entries)}, RSA signature size: {len(rsa_bytes)} bytes")
    finally:
        if is_temp_pem and os.path.exists(actual_pem):
            try:
                os.remove(actual_pem)
            except Exception:
                pass

def main():
    parser = argparse.ArgumentParser(description="Sign APK with Android 4.1.2 Harmony-compatible v1 JAR signature")
    parser.add_argument('-i', '--input', required=True, help="Path to input APK")
    parser.add_argument('-o', '--output', required=True, help="Path to output signed APK")
    parser.add_argument('-k', '--key', default=None, help="Path to PEM certificate/private key (auto-generated if omitted)")
    args = parser.parse_args()

    sign_apk(args.input, args.output, args.key)

if __name__ == '__main__':
    main()
