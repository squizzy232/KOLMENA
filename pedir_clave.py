"""Lo ejecuta claude (apiKeyHelper) en los chats libres con clave API: se la pide a KOLMENA y la escribe."""
import socket
import sys

with socket.socket(socket.AF_UNIX) as s:
    s.settimeout(8)
    s.connect(sys.argv[1])
    clave = s.makefile("rb").read()
if not clave:
    sys.exit("KOLMENA no ha dado la clave.")
sys.stdout.write(clave.decode())
