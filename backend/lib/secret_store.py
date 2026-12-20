"""Windows DPAPI 加解密（自定义模型 api_key 用）。

豆包审查 B-P0：api_key 明文存 DB，SaaS 是 P0；单机也建议加密。
用 Windows 自带的 CryptProtectData / CryptUnprotectData（当前用户绑定），
不需要额外依赖，也不需要自己管主密钥。

非 Windows 或调用失败时回退到明文（带前缀标识），保证功能不中断。
已知风险：非 Windows 部署（Linux/macOS/Docker）没有 DPAPI，自定义模型 api_key
会以 ``plain:<明文>`` 写库；单机自用可接受，多用户/公网部署前必须接入系统密钥库
或 Fernet 等加密方案（本轮不引入新加密依赖）。回退时打 warning 日志，不打印明文。
"""
from __future__ import annotations

import base64
import logging
import sys

log = logging.getLogger("novel.secret_store")

PREFIX = "dpapi:"       # 加密数据前缀
PLAIN = "plain:"        # 明文回退前缀

_IS_WIN = sys.platform == "win32"


def _win_crypt(data: bytes, protect: bool) -> bytes | None:
    if not _IS_WIN:
        return None
    try:
        import ctypes
        import ctypes.wintypes as wt

        class DATA_BLOB(ctypes.Structure):
            _fields_ = [("cbData", wt.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

        crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

        def _blob(b: bytes) -> DATA_BLOB:
            buf = ctypes.create_string_buffer(b, len(b))
            return DATA_BLOB(len(b), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))

        blob_in = _blob(data)
        blob_out = DATA_BLOB()
        fn = crypt32.CryptProtectData if protect else crypt32.CryptUnprotectData
        CRYPTPROTECT_UI_FORBIDDEN = 0x1
        if protect:
            ok = fn(ctypes.byref(blob_in), None, None, None, None,
                    CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(blob_out))
        else:
            ok = fn(ctypes.byref(blob_in), None, None, None, None,
                    CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(blob_out))
        if not ok:
            return None
        try:
            out = ctypes.string_at(blob_out.pbData, blob_out.cbData)
        finally:
            kernel32.LocalFree(blob_out.pbData)
        return out
    except Exception:
        return None


def encrypt(plain: str) -> str:
    """加密敏感字符串。成功返回 `dpapi:<base64>`，失败返回 `plain:<原文>`。"""
    if not plain:
        return ""
    raw = _win_crypt(plain.encode("utf-8"), protect=True)
    if raw:
        return PREFIX + base64.b64encode(raw).decode("ascii")
    log.warning(
        "secret_store: DPAPI 不可用（非 Windows 或调用失败），敏感值将以 plain: 明文存储；"
        "非 Windows 部署属已知风险，仅单机自用可接受，多用户/公网部署前须接入加密存储"
    )
    return PLAIN + plain


def decrypt(stored: str) -> str:
    """解密。兼容旧的明文（无前缀直接返回）。"""
    if not stored:
        return ""
    if stored.startswith(PLAIN):
        return stored[len(PLAIN):]
    if stored.startswith(PREFIX):
        try:
            raw = base64.b64decode(stored[len(PREFIX):])
        except Exception:
            return ""
        out = _win_crypt(raw, protect=False)
        if out is None:
            return ""
        try:
            return out.decode("utf-8")
        except UnicodeDecodeError:
            return ""
    # 旧数据：明文
    return stored


def is_encrypted(stored: str) -> bool:
    """判断存储串是否为加密后的密文格式。"""
    return bool(stored) and stored.startswith(PREFIX)
