"""Offline WSS validation and opt-in USB provisioning for Sprout on macOS."""
import argparse
import fcntl
import getpass
import os
import re
import select
import stat
import sys
import termios
import time
import warnings
from contextlib import contextmanager


class PairError(Exception):
    """Messages are fixed strings. Never display bytes from the serial port."""


class Parser(argparse.ArgumentParser):
    def error(self, message):
        # Unknown arguments might include a mistakenly supplied credential.
        super().error("參數錯誤。請用 --help 查看用法，切勿在命令列輸入密鑰。")


def endpoint(value):
    prefix, suffix = "wss://", "/xiaozhi/v1/"
    if value.startswith(prefix) and value.endswith(suffix):
        value = value[len(prefix):-len(suffix)]
    labels = value.split(".")
    if (len(value) > 253 or len(labels) < 2 or
            not all(re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", x)
                    for x in labels) or not "a" <= labels[-1][0] <= "z"):
        raise PairError("請提供小寫 DNS 網域或完整的 wss://網域/xiaozhi/v1/ 網址。")
    return prefix + value + suffix


def validate_token(value):
    if not re.fullmatch(r"[a-f0-9]{64}", value) or len(set(value)) < 8:
        raise PairError("裝置密鑰須為 64 個小寫十六進位字元，至少含 8 種不同字元。")


def secret():
    if not sys.stdin.isatty():
        raise PairError("請使用本機互動式終端機。")
    with warnings.catch_warnings():
        # getpass may otherwise fall back to echoed input.
        warnings.simplefilter("error", getpass.GetPassWarning)
        try:
            value = getpass.getpass("裝置專用密鑰（隱藏輸入）：")
        except (getpass.GetPassWarning, termios.error, OSError, EOFError):
            raise PairError("無法安全讀取密鑰，已停止。") from None
    validate_token(value)
    return value


def check_port(path):
    if sys.platform != "darwin" or not re.fullmatch(r"/dev/cu\.usb[A-Za-z0-9._-]+", path):
        raise PairError("請在 Mac 指定單一 /dev/cu.usb… 序列埠。")


@contextmanager
def serial_port(path):
    check_port(path)
    before = os.lstat(path)
    if not stat.S_ISCHR(before.st_mode):
        raise PairError("USB 埠必須是字元裝置，不能使用連結。")
    fd = os.open(path, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK | os.O_NOFOLLOW)
    try:
        if not os.path.samestat(before, os.fstat(fd)) or not os.isatty(fd):
            raise PairError("序列埠已變更或無效。")
        fcntl.ioctl(fd, termios.TIOCEXCL)
        attrs = termios.tcgetattr(fd)
        attrs[:6] = [0, 0, termios.CLOCAL | termios.CREAD | termios.CS8,
                     0, termios.B115200, termios.B115200]
        attrs[6][termios.VMIN], attrs[6][termios.VTIME] = 1, 0
        termios.tcsetattr(fd, termios.TCSANOW, attrs)
        termios.tcflush(fd, termios.TCIFLUSH)
        yield fd
    finally:
        os.close(fd)


def wait_io(fd, writing, deadline):
    left = deadline - time.monotonic()
    if left <= 0:
        raise PairError("USB 配對逾時。")
    r, w, _ = select.select([] if writing else [fd], [fd] if writing else [], [], left)
    if not (r or w):
        raise PairError("USB 配對逾時。")


def send(fd, data, deadline):
    while data:
        wait_io(fd, True, deadline)
        try:
            n = os.write(fd, data)
        except BlockingIOError:
            continue
        if not n:
            raise PairError("USB 連線中斷。")
        data = data[n:]


def response(fd, deadline):
    line = bytearray()
    while True:
        wait_io(fd, False, deadline)
        try:
            chunk = os.read(fd, 256)
        except BlockingIOError:
            continue
        if not chunk:
            raise PairError("USB 連線中斷。")
        for c in chunk:
            if c == 10:
                if line.startswith(b"SP1 "):
                    return bytes(line)
                line.clear()
            elif len(line) < 512:
                line.append(c)
            else:
                raise PairError("裝置訊息過長。")


def exchange(fd, url, token):
    if endpoint(url) != url:
        raise PairError("網址格式錯誤。")
    validate_token(token)
    deadline = time.monotonic() + 8
    send(fd, b"SP1 HELLO\n", deadline)
    match = re.fullmatch(rb"SP1 READY ([a-f0-9]{16})", response(fd, deadline))
    if not match:
        raise PairError("裝置未就緒，未傳送密鑰。")
    nonce = match[1]
    termios.tcflush(fd, termios.TCIFLUSH)
    send(fd, b"SP1 SET " + nonce + b" " + url.encode("ascii") + b" " +
         token.encode("ascii") + b"\n", deadline)
    if response(fd, deadline) != b"SP1 OK " + nonce:
        raise PairError("裝置未確認配對。")


def main(argv=None):
    parser = Parser(description="預設僅離線檢查網址，不連線也不寫入。", allow_abbrev=False)
    parser.add_argument("domain", help="小寫網域或完整 WSS 網址")
    parser.add_argument("--apply", metavar="USB_PORT", help="經確認後透過指定的 USB 埠寫入配對設定")
    args = parser.parse_args(argv)
    try:
        url = endpoint(args.domain)
        if args.apply is None:
            print("網址格式通過。未檢查 DNS、憑證或裝置，也未寫入。")
            return 0
        check_port(args.apply)
        value = secret()
        print("即將配對", url, "至", args.apply)
        if input("確認裝置及網域後，按住上鍵開機約 3 秒，保持按住並輸入 PAIR 繼續：") != "PAIR":
            raise PairError("已取消。")
        with serial_port(args.apply) as fd:
            exchange(fd, url, value)
        print("裝置已確認儲存配對資料。請鬆開上鍵，手動重新開機。尚未驗證 VPS 連線。")
        return 0
    except PairError as exc:
        print(str(exc), file=sys.stderr)
    except (termios.error, OSError, EOFError, KeyboardInterrupt, ValueError):
        print("USB 或終端機操作中斷。", file=sys.stderr)
    if args.apply is not None:
        print("未完成確認。若已傳送設定，寫入結果可能未知。請勿自動重試。", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
