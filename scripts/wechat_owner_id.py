"""Administrator-only one-time OpenID lookup; never deployed as an HTTP endpoint."""

import getpass
import os
import re
from urllib.parse import urlencode

from quant_news_monitor.mini_gateway import read_json


def main():
    appid = os.environ.get("WECHAT_APP_ID", "")
    secret = os.environ.get("WECHAT_APP_SECRET", "")
    if not re.fullmatch(r"wx[0-9a-fA-F]{16}", appid) or not secret:
        raise SystemExit("Set WECHAT_APP_ID and WECHAT_APP_SECRET on this trusted server first")
    code = getpass.getpass("Fresh wx.login code (hidden input): ").strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]{8,256}", code):
        raise SystemExit("Invalid login code")
    try:
        value = read_json("https://api.weixin.qq.com/sns/jscode2session?" + urlencode({
            "appid": appid, "secret": secret, "js_code": code, "grant_type": "authorization_code"}))
    except Exception:
        raise SystemExit("WeChat lookup failed; credentials and response details were not logged") from None
    if value.get("errcode") or not value.get("openid"):
        raise SystemExit("WeChat rejected the code; get a new wx.login code and retry")
    print("Owner OpenID (server configuration only): " + value["openid"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
