"""Opt-in HTTPS listener sharing the existing app, never a second inventory."""
import hashlib
import hmac
import io
import ipaddress
import json
import secrets
import socket
import threading
import time
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qs

import uvicorn
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, RedirectResponse, Response

from .settings import protect

PRIVATE = tuple(ipaddress.ip_network(net) for net in ('10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16'))


def home_ip(value):
    try:
        address = ipaddress.IPv4Address(value)
    except ipaddress.AddressValueError:
        raise ValueError('Enter this PC’s home-network IPv4 address') from None
    if not any(address in network for network in PRIVATE):
        raise ValueError('Use a private home-network address, such as 192.168.x.x')
    return str(address)


def suggested_ip():
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.connect(('192.168.20.109', 445))  # Routing lookup; no file server data sent.
            return home_ip(probe.getsockname()[0])
    except (OSError, ValueError):
        return ''


class HomeAccess:
    def __init__(self, app, root):
        self.app, self.root = app, Path(root) / 'home-access'
        self.path = self.root / 'settings.json'
        self.values = json.loads(self.path.read_text('utf-8')) if self.path.exists() else {}
        self.server = self.thread = self.socket = None
        self.lock = threading.RLock()
        self.sessions, self.attempts = {}, []
        self.error = None

    @property
    def url(self):
        return f'https://{self.values.get("address", "")}:8766'

    def status(self):
        return dict(enabled=bool(self.thread and self.thread.is_alive()), configured=bool(self.values.get('enabled')),
                    address=self.values.get('address') or suggested_ip(), url=self.url if self.values.get('address') else '',
                    fingerprint=self.values.get('fingerprint', ''), error=self.error, remote=False)

    def persist(self):
        self.root.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix('.tmp')
        temporary.write_text(json.dumps(self.values), encoding='utf-8')
        temporary.replace(self.path)

    def configure(self, address, password):
        address = home_ip(address)
        if len(password) < 12 or len(password) > 128:
            raise ValueError('Choose a home-access password between 12 and 128 characters')
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import rsa
        from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID
        with self.lock:
            self.stop()
            self.root.mkdir(parents=True, exist_ok=True)
            # Reuse the certificate while its address and validity remain unchanged.
            cert_path, key_path = self.root / 'host.cer', self.root / 'host.key'
            reuse = False
            if cert_path.exists() and key_path.exists() and self.values.get('address') == address:
                try:
                    cert = x509.load_pem_x509_certificate(cert_path.read_bytes())
                    old_password = protect(self.values['key_password'], decrypt=True)
                    old_key = serialization.load_pem_private_key(key_path.read_bytes(), old_password.encode())
                    def public_bytes(key):
                        return key.public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
                    reuse = (cert.not_valid_after_utc > datetime.now(timezone.utc) + timedelta(days=7)
                             and public_bytes(old_key.public_key()) == public_bytes(cert.public_key()))
                except Exception:
                    reuse = False  # A damaged key or a different Windows account can re-pair safely.
            if not reuse:
                key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
                name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'eBay Draft Lister Home')])
                now = datetime.now(timezone.utc)
                cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
                        .serial_number(x509.random_serial_number()).not_valid_before(now - timedelta(minutes=5))
                        .not_valid_after(now + timedelta(days=365))
                        .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address(address))]), False)
                        .add_extension(x509.BasicConstraints(ca=False, path_length=None), True)
                        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), False)
                        .sign(key, hashes.SHA256()))
                key_password = secrets.token_urlsafe(32)
                # Encrypt the TLS key, then protect its password with this Windows account.
                protected_password = protect(key_password)
                key_path.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                                       serialization.BestAvailableEncryption(key_password.encode())))
                cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
                self.values['key_password'] = protected_password
            salt = secrets.token_hex(16)
            self.values.update(address=address, enabled=True, salt=salt,
                               password_hash=hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=16384, r=8, p=1).hex(),
                               fingerprint=cert.fingerprint(hashes.SHA256()).hex().upper())
            self.persist()
            try:
                self.start()
            except Exception:
                self.values['enabled'] = False
                self.persist()
                raise
            return self.status()

    def start(self):
        if not self.values.get('enabled'):
            return
        address = home_ip(self.values['address'])
        password = protect(self.values['key_password'], decrypt=True)
        self.socket = socket.socket()
        try:
            if hasattr(socket, 'SO_EXCLUSIVEADDRUSE'):
                self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            self.socket.bind((address, 8766))
            self.socket.listen(128)
            self.server = uvicorn.Server(uvicorn.Config(self, host=address, port=8766, lifespan='off',
                ssl_certfile=str(self.root / 'host.cer'), ssl_keyfile=str(self.root / 'host.key'),
                ssl_keyfile_password=password, proxy_headers=False, access_log=False, log_config=None))
            self.thread = threading.Thread(target=self.server.run, kwargs={'sockets': [self.socket]}, daemon=True)
            self.thread.start()
            deadline = time.monotonic() + 10
            while not self.server.started:
                if not self.thread.is_alive() or time.monotonic() > deadline:
                    raise RuntimeError('Home access could not start. Check this PC’s network address and port 8766.')
                time.sleep(.05)
            self.error = None
        except Exception:
            self.stop()
            raise

    def stop(self, disable=False):
        if disable:
            self.values['enabled'] = False
            self.persist()
        self.sessions.clear()
        if self.server:
            self.server.should_exit = True
        if self.thread and self.thread is not threading.current_thread():
            self.thread.join(timeout=15)
        if self.socket:
            self.socket.close()
        self.server = self.thread = self.socket = None

    def kit(self):
        if not self.values.get('enabled'):
            raise ValueError('Enable home access before downloading laptop setup')
        fingerprint, url = self.values['fingerprint'], self.url
        setup = rf'''$ErrorActionPreference = 'Stop'
$certPath = Join-Path $PSScriptRoot 'eBay-Lister-Home.cer'
$cert = [System.Security.Cryptography.X509Certificates.X509Certificate2]::new($certPath)
$sha = [System.Security.Cryptography.SHA256]::Create()
$fingerprint = ([BitConverter]::ToString($sha.ComputeHash($cert.RawData))).Replace('-', '')
if ($fingerprint -ne '{fingerprint}') {{ throw 'Certificate does not match this setup package.' }}
Write-Host 'This trusts only your Draft Lister host certificate for this Windows user.'
Write-Host 'Compare this fingerprint with Home access on your main PC:'
Write-Host $fingerprint
if ((Read-Host 'Type TRUST to install and create the laptop shortcut') -cne 'TRUST') {{ exit }}
Import-Certificate -FilePath $certPath -CertStoreLocation Cert:\CurrentUser\Root | Out-Null
$edge = @("${{env:ProgramFiles(x86)}}\Microsoft\Edge\Application\msedge.exe", "$env:ProgramFiles\Microsoft\Edge\Application\msedge.exe") | Where-Object {{ Test-Path -LiteralPath $_ }} | Select-Object -First 1
if (-not $edge) {{ throw 'Microsoft Edge was not found.' }}
$shell = New-Object -ComObject WScript.Shell
$shortcut = $shell.CreateShortcut((Join-Path ([Environment]::GetFolderPath('Desktop')) 'eBay Draft Lister - Home.lnk'))
$shortcut.TargetPath = $edge
$shortcut.Arguments = '--app={url}'
$shortcut.Save()
Write-Host 'Open eBay Draft Lister - Home on the Desktop and enter your home-access password.'
'''
        stream = io.BytesIO()
        with zipfile.ZipFile(stream, 'w', zipfile.ZIP_DEFLATED) as package:
            package.writestr('eBay-Lister-Home.cer', (self.root / 'host.cer').read_bytes())
            package.writestr('setup-laptop.ps1', setup)
            package.writestr('Setup laptop.cmd', '@echo off\r\npowershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0setup-laptop.ps1"\r\npause\r\n')
            package.writestr('READ ME.txt', f'Extract this folder on the laptop, then run Setup laptop.cmd.\nMain PC address: {url}\nKeep the main PC app open. Use the home-access password chosen there.\nNo API keys or inventory are stored in this package.\n')
        return stream.getvalue()

    async def __call__(self, scope, receive, send):
        if scope['type'] != 'http':
            return
        if not self.values.get('enabled'):
            return await Response('Home access is off', 403)(scope, receive, send)
        request = Request(scope, receive)
        try:
            address = ipaddress.ip_address(request.client.host)
            private = address.version == 4 and any(address in network for network in PRIVATE)
        except ValueError:
            private = False
        origin = request.headers.get('origin')
        valid_origin = not origin or origin == self.url
        mutating = request.method not in ('GET', 'HEAD')
        if (not private or request.url.scheme != 'https' or request.headers.get('host') != self.url[8:]
                or not valid_origin or (mutating and origin != self.url)):
            return await Response('Home network request rejected', 403)(scope, receive, send)
        path = request.url.path
        if path == '/login':
            if request.method == 'GET':
                response = HTMLResponse(LOGIN)
                response.headers['Content-Security-Policy'] = "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'"
            elif request.method == 'POST':
                now = time.monotonic()
                with self.lock:
                    self.attempts = [(ip, at) for ip, at in self.attempts if now - at < 60]
                    limited = len(self.attempts) >= 30 or sum(ip == request.client.host for ip, _ in self.attempts) >= 5
                    if not limited:
                        self.attempts.append((request.client.host, now))
                if limited:
                    return await Response('Too many attempts. Wait one minute.', 429)(scope, receive, send)
                content = bytearray()
                async for chunk in request.stream():
                    content.extend(chunk)
                    if len(content) > 2048:
                        return await Response('Login too large', 413)(scope, receive, send)
                password = parse_qs(content.decode('utf-8', errors='replace')).get('password', [''])[0]
                computed = hashlib.scrypt(password.encode(), salt=bytes.fromhex(self.values['salt']), n=16384, r=8, p=1).hex()
                if not hmac.compare_digest(computed, self.values['password_hash']):
                    return await HTMLResponse(LOGIN.replace('Sign in to your shared inventory.', 'Incorrect password. Please try again.'), 401)(scope, receive, send)
                with self.lock:
                    self.sessions = {key: expiry for key, expiry in self.sessions.items() if expiry > now}
                    if len(self.sessions) >= 32:
                        self.sessions.pop(next(iter(self.sessions)))
                    token = secrets.token_urlsafe(32)
                    self.sessions[token] = now + 12 * 3600
                response = RedirectResponse('/', 303)
                response.set_cookie('lister_home', token, max_age=12 * 3600, secure=True, httponly=True, samesite='strict')
            else:
                response = Response(status_code=405)
            response.headers['Cache-Control'] = 'no-store'
            return await response(scope, receive, send)
        token = request.cookies.get('lister_home', '')
        if self.sessions.get(token, 0) <= time.monotonic():
            response = JSONResponse({'detail': 'Session expired. Reopen the home app and sign in.'}, 401) if path.startswith('/api/') else RedirectResponse('/login', 303)
            return await response(scope, receive, send)
        if path == '/logout' and request.method == 'POST':
            self.sessions.pop(token, None)
            response = RedirectResponse('/login', 303)
            response.delete_cookie('lister_home', secure=True, httponly=True, samesite='strict')
            return await response(scope, receive, send)
        if ((path.startswith('/api/sharing') and not (path == '/api/sharing' and request.method == 'GET'))
                or (path == '/api/config' and request.method != 'GET') or path in ('/docs', '/redoc', '/openapi.json')):
            return await Response('Manage connections and sharing on the main PC', 403)(scope, receive, send)
        scope['lister.remote'] = True
        async def secure_send(message):
            if message['type'] == 'http.response.start':
                message.setdefault('headers', []).extend([(b'cache-control', b'no-store'), (b'x-frame-options', b'DENY'), (b'referrer-policy', b'no-referrer')])
            await send(message)
        return await self.app(scope, receive, secure_send)


LOGIN = '''<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>eBay Draft Lister · Home</title><style>body{background:#111815;color:#e2e9e6;font:16px Segoe UI;margin:12vh auto;padding:24px;max-width:420px}input,button{box-sizing:border-box;width:100%;padding:12px;margin-top:12px;border:1px solid #567663;border-radius:6px;background:#203b2c;color:white}button{cursor:pointer}</style></head><body><h1>eBay Draft Lister</h1><p>Sign in to your shared inventory.</p><form method="post" action="/login"><label>Home-access password<input type="password" name="password" required maxlength="128" autocomplete="current-password" autofocus></label><button>Sign in</button></form><p>Your main PC must stay on with the app open.</p></body></html>'''
