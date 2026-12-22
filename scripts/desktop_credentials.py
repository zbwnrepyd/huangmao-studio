"""桌面启动凭据：完整环境变量优先，否则读取本机钥匙串。"""
import ctypes
import ctypes.util
import getpass
import json
import os
import subprocess
import sys
import warnings

NAMES = ("FEISHU_APP_ID", "FEISHU_APP_SECRET", "FEISHU_APP_TOKEN")
SERVICE = "cn.huangmao.studio.feishu"
ACCOUNT = "desktop"


def fail(message):
    print(message, file=sys.stderr)
    raise SystemExit(1)


def configure():
    if sys.platform != "darwin":
        fail("钥匙串配置仅支持 macOS。")
    print("请输入三项飞书配置；输入不回显，整组保存到登录钥匙串。")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            values = [getpass.getpass(name + ": ").strip() for name in NAMES]
    except (EOFError, KeyboardInterrupt, getpass.GetPassWarning):
        fail("已取消，钥匙串未修改。")
    if not all(values):
        fail("配置不完整，钥匙串未修改。")
    data = json.dumps(dict(zip(NAMES, values)), ensure_ascii=True).encode()
    security = ctypes.CDLL(ctypes.util.find_library("Security"))
    core = ctypes.CDLL(ctypes.util.find_library("CoreFoundation"))
    find = security.SecKeychainFindGenericPassword
    find.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_char_p, ctypes.c_uint32, ctypes.c_char_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
    find.restype = ctypes.c_int32
    add = security.SecKeychainAddGenericPassword
    add.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_char_p, ctypes.c_uint32, ctypes.c_char_p, ctypes.c_uint32, ctypes.c_void_p, ctypes.c_void_p]
    add.restype = ctypes.c_int32
    update = security.SecKeychainItemModifyAttributesAndData
    update.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32, ctypes.c_void_p]
    update.restype = ctypes.c_int32
    core.CFRelease.argtypes = [ctypes.c_void_p]
    core.CFRelease.restype = None
    service, account = SERVICE.encode(), ACCOUNT.encode()
    item = ctypes.c_void_p()
    status = find(None, len(service), service, len(account), account, None, None, ctypes.byref(item))
    if status == 0:
        try:
            status = update(item, None, len(data), data)
        finally:
            core.CFRelease(item)
    elif status == -25300:  # errSecItemNotFound
        status = add(None, len(service), service, len(account), account, len(data), data, None)
    if status:
        fail(f"钥匙串保存失败（系统状态码 {status}）；请检查登录钥匙串是否解锁及授权。")
    print("已保存。现在回到桌面项目，对 Codex 说「开工」。")


def credentials(env):
    values = [env.get(name, "").strip() for name in NAMES]
    if all(values):
        return dict(zip(NAMES, values))
    if sys.platform != "darwin":
        fail("缺少完整的飞书环境变量；钥匙串读取仅支持 macOS。")
    try:
        result = subprocess.run(
            ["/usr/bin/security", "find-generic-password", "-s", SERVICE, "-a", ACCOUNT, "-w"],
            capture_output=True, text=True, check=True,
        )
        stored = json.loads(result.stdout)
        if not isinstance(stored, dict):
            raise ValueError
        values = [stored.get(name) for name in NAMES]
        if not all(isinstance(value, str) and value.strip() for value in values):
            raise ValueError
    except (OSError, subprocess.SubprocessError, ValueError):
        fail("无法读取完整的飞书钥匙串配置；请解锁并授权钥匙串，或双击 scripts/配置飞书钥匙串.command 重新配置。")
    return dict(zip(NAMES, (value.strip() for value in values)))


def main():
    if sys.argv[1:] == ["--setup"]:
        configure()
        return
    args = sys.argv[1:]
    if args and (len(args) != 2 or args[0] != "--offset" or not args[1].isascii() or not args[1].isdigit()):
        fail("用法：bash scripts/desktop.sh [--offset 非负整数]")
    if not args:
        args = ["--with-columns"]
    env = os.environ.copy()
    env.update(credentials(env))
    os.execvpe(sys.executable, [sys.executable, "-m", "hm", "--online", "today", *args], env)


if __name__ == "__main__":
    main()
