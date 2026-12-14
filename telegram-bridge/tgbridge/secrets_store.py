"""Token source interface. The token lives only in Windows Credential Manager
(or a current-user DPAPI file). Nothing here writes or prints it."""
import ctypes
import sys


class TokenUnavailable(Exception):
    pass


class TokenProvider:
    def get_token(self):
        raise NotImplementedError


class StaticTokenProvider(TokenProvider):
    """Test double only."""

    def __init__(self, token):
        self._token = token

    def get_token(self):
        return self._token


class WindowsCredentialProvider(TokenProvider):
    """Reads a Generic credential (CredReadW). Store it once with e.g.
    `cmdkey /generic:orca-telegram-bridge /user:bot /pass` (prompts, no echo)."""

    def __init__(self, target):
        self.target = target

    def get_token(self):
        if sys.platform != "win32":
            raise TokenUnavailable("Credential Manager is Windows only")
        from ctypes import wintypes

        class CREDENTIAL(ctypes.Structure):
            _fields_ = [("Flags", wintypes.DWORD), ("Type", wintypes.DWORD),
                        ("TargetName", wintypes.LPWSTR), ("Comment", wintypes.LPWSTR),
                        ("LastWritten", wintypes.FILETIME), ("CredentialBlobSize", wintypes.DWORD),
                        ("CredentialBlob", ctypes.POINTER(ctypes.c_char)), ("Persist", wintypes.DWORD),
                        ("AttributeCount", wintypes.DWORD), ("Attributes", ctypes.c_void_p),
                        ("TargetAlias", wintypes.LPWSTR), ("UserName", wintypes.LPWSTR)]

        advapi = ctypes.WinDLL("advapi32", use_last_error=True)
        pcred = ctypes.POINTER(CREDENTIAL)()
        if not advapi.CredReadW(self.target, 1, 0, ctypes.byref(pcred)):
            raise TokenUnavailable("credential '%s' not found" % self.target)
        try:
            c = pcred.contents
            raw = ctypes.string_at(c.CredentialBlob, c.CredentialBlobSize)
            # cmdkey stores UTF-16LE; tolerate UTF-8 too.
            try:
                tok = raw.decode("utf-16-le")
            except UnicodeDecodeError:
                tok = raw.decode("utf-8")
            return tok.strip().strip("\x00")
        finally:
            advapi.CredFree(pcred)
